# 设计说明 · #17277 物流派单事件流可观测性

## 1. 问题域与故障模型
物流派单的埋点日志由各端异步上报，进入观测库时常见四类问题：
- **乱序到达**：PICKED_UP 比 MATCHED 先到，按入账顺序直接拼时间线会得到错乱阶段；
- **重复重放**：同一事件被重投多次，计数和耗时被重复累计；
- **长尾不可见**：只上报平均耗时，看不出 ACCEPTED→PICKED_UP 的 99 分位拖着不动；
- **告警抖动/刷屏**：瞬时尖峰直接响铃，或者持续违约时每次采样都重复提醒，恢复时没有 RESOLVED。

参考解把「入账 → 时间线重建 → 分位/直方图 → 停滞检测/快照 → 告警状态机 → 去重」拆成 9 个可独立验证的接口，
全部只依赖 Python 3.12 标准库与 SQLite，无网络、无第三方 SDK。

## 2. 数据模型（2 张表）
| 表 | 作用 | 关键约束 |
| --- | --- | --- |
| `events` | 派单事件观测日志 | `event_id TEXT PRIMARY KEY`，`order_id/stage/at/arrived_at NOT NULL`；`rowid` 保留入账顺序 |
| `alerts` | 告警表结构（契约占位） | `alert_id INTEGER PRIMARY KEY AUTOINCREMENT`，`name/fingerprint/state/at NOT NULL` |

`events` 的主键天然去重；`rowid` 递增顺序即入账顺序，用于 `out_of_order` 的判定。
`alerts` 表由 `init_db` 按契约创建（`CREATE TABLE IF NOT EXISTS`，可重复调用），
`AlertStateMachine` 按题面契约是纯内存状态机，`history` 在进程内保存，不写入该表（持久化不是本单目标）。

## 3. 关键算法与边界决策
1. **整批先校验后写入**：`ingest_events` 先遍历整批做类型/阶段/时间戳/重复校验（重复同时检查库内与本批内
   的 `seen` 集合），任一条不合法直接抛异常且一条都不写；校验全部通过后再逐条 `INSERT` 并 `commit`，返回条数。
2. **时间线排序**：按 `(at ASC, STAGE_RANK ASC, event_id ASC)` 排序。`STAGE_RANK`：CREATED=0、MATCHED=1、
   ACCEPTED=2、PICKED_UP=3、DELIVERED=4、CANCELLED=5（CANCELLED 排最后，但仍是 terminal）。
   同一秒同阶段的事件用 `event_id` 升序打破平局，保证结果确定。
3. **乱序判定**：按 `rowid ASC` 遍历该订单事件的 `at`，维护 `max_seen`；某条 `at < max_seen` 即
   `out_of_order=True`（严格小于；相等不算乱序）。
4. **线性插值分位**：订单时间线中 `from_stage` 首次出现之后第一个 `to_stage` 的 `at` 差为样本；
   样本升序后 `rank=(n-1)*p/100`，`lo=floor(rank)`、`hi=ceil(rank)`，
   `value=s[lo]+(s[hi]-s[lo])*(rank-lo)`，四舍五入 3 位。`p` 越界 `[0,100]` 抛 `ValueError`，未知阶段抛 `InvalidStage`，
   无样本抛 `NoSamples`。同一订单有多个 `to_stage` 时只取 `from` 之后的第一个。
5. **直方图**：`bounds` 必须非空且严格升序；用 `bisect_left` 让 `value <= b` 落入以 `b` 为上界的桶；
   键名整数边界不带 `.0`（`10.0 → '<=10'`），非整数原样（`10.5 → '<=10.5'`）；空样本返回全 0。
6. **停滞检测**：终态（DELIVERED/CANCELLED）跳过；`age = now - last_at`，`age >= threshold_sec` 含等号；
   `age_sec` 四舍五入 3 位；按 `(-age_sec, order_id)` 排序；`threshold_sec <= 0` 抛 `ValueError`。
7. **管道快照**：未完成订单按最后阶段分组（只输出 open>0 的阶段，按阶段名升序），
   `oldest_age_sec = round(max(now - last_at), 3)`，`stalled_orders` 以 1800.0 秒为默认阈值。
8. **告警状态机**：`fingerprint = f'{name}:{json.dumps(labels or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))}'`；
   违约（`value >= threshold`）由 OK/RESOLVED → PENDING 并记 `pending_since`；PENDING 满 `for_sec`（含等号）→ FIRING；
   FIRING 期间每满 `cooldown_sec`（含等号）再发一次 FIRING；恢复（`value < threshold`）由 PENDING/FIRING → RESOLVED；
   `NOOP` 不写入 `history`。不同 label 组合是互不影响的独立 fingerprint。
9. **去重抑制**：按 `(at, fingerprint)` 升序（不修改入参）；同 fingerprint 与**上一次保留**的 `at` 差
   `< window_sec` 时抑制，`>= window_sec` 时保留；`window_sec <= 0` 抛 `ValueError`。

## 4. 测试策略
- `tests/test_outputs.py` 共 25 条：8 条包结构/里程碑 DAG/遥测/变异/审计/许可/环境/绝对路径检查 +
  17 条行为测试（`init_db` 表结构幂等、入账校验与重复、整批原子性与批内重复、时间线重建与乱序、
  同 `at` 平局与 CANCELLED 序号、线性插值分位、无有序对跳过、直方图边界与极端值、停滞边界与排序、
  管道快照与舍入、告警状态机 PENDING/FIRING/RESOLVED、label 隔离与冷却边界、去重窗口边界与入参不变性、
  固定种子随机场景与独立 oracle 对照）。
- 空提交（`starter/` 空桩）运行判分必须非 0 退出（`scripts/run.sh` 第 2 步与 `audit_check.py` 均复核）。
- 变异测试 8 个语义变异体（`scripts/mutation_check.py`）：停滞边界严格化、PENDING 边界严格化、去重窗口含等号、
  直方图上界独占、时间线同 `at` 阶段序号反转、乱序检测失效、冷却忽略、分位退化为最近秩，全部被杀
  （`docs/mutation_report.json`）。
- 静态：`ruff`（E/F/I/UP/B/SIM/C4）0 告警，`mypy`（`check_untyped_defs` 等）0 错误。

## 5. 已知边界与不做的事
- 单机 SQLite / 纯内存状态机，不做多进程并发写竞争、不做 WAL/锁超时测试。
- 不实现真实日志采集管道（Kafka/OpenTelemetry collector）、不做 HTTP API 或前端面板。
- `alerts` 表只作为契约表结构创建；告警状态机的 `history` 不落库（持久化不在本单范围）。
- 不做非确定性（NaN/Inf）时间戳的专门校验；`at` 为有限 float 是调用方契约。
- 运行期无网络、不读环境变量、不含任何真实凭证或个人数据。
