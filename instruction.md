# 任务：物流派单事件流可观测性：乱序时间线重建、阶段耗时直方图分位、停滞运单检测与多窗口告警状态机

## 背景
物流派单的埋点日志各阶段乱序上报：取件比匹配先到、重复事件重放、时间线拼不出来；阶段耗时只会算平均数，长尾在哪一段说不清；运单卡在 ACCEPTED 半小时没人发现；告警要么抖一下就响、要么响了没人唤醒、同一告警反复刷屏。团队需要可复现、可判分的可观测性工程环境，把时间线、分位、停滞检测和告警状态机做成可验证的模块。

## 环境约定
- Python 3.12，仅标准库 + `sqlite3`（SQLite 派单事件观测库 `events` / `alerts`，纯内存告警状态机 `AlertStateMachine`），无网络访问，无第三方 SDK。
- 交付目录 `app/`（包内模块 `app/dispatch_observability.py`），环境变量 `HARBOR_WORKDIR` 指向提交根目录；`starter/app/dispatch_observability.py` 是空桩（任何属性访问抛 `NotImplementedError`），`solution/solve.sh` 把参考解注入 `HARBOR_WORKDIR/app/`。
- 时间戳用 Unix 秒（float），时区无关；所有浮点输出四舍五入到 3 位小数。
- 运行期只读环境变量，代码内不得出现任何真实凭证、真实个人数据或生产数据。

## 接口契约

### 常量与异常
- `STAGES = ("CREATED", "MATCHED", "ACCEPTED", "PICKED_UP", "DELIVERED", "CANCELLED")`；`STAGE_RANK` 中 `CREATED=0`、`MATCHED=1`、`ACCEPTED=2`、`PICKED_UP=3`、`DELIVERED=4`、`CANCELLED=5`；`TERMINAL_STAGES = ("DELIVERED", "CANCELLED")`；`DEFAULT_STALL_THRESHOLD_SEC = 1800.0`。
- 异常均继承 `ObservabilityError(Exception)`：`InvalidStage`、`InvalidTimestamp`、`DuplicateEvent`、`UnknownOrder`、`NoSamples`。

### 1. `init_db(conn) -> None`
建表（`CREATE TABLE IF NOT EXISTS` 并 `commit`）：
- `events(event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, stage TEXT NOT NULL, at REAL NOT NULL, arrived_at REAL NOT NULL)`
- `alerts(alert_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL)`

### 2. `ingest_events(conn, events, arrived_at=0.0) -> int`
- `events` 为 `dict(event_id, order_id, stage, at)` 列表。
- `event_id`、`order_id` 必须是非空 `str`（否则 `ValueError`）；`stage` 不在 `STAGES` 抛 `InvalidStage`；`at < 0` 抛 `InvalidTimestamp`；`event_id` 已存在于 `events` 表或在本批内重复抛 `DuplicateEvent`。
- **整批先校验后写入**：任一条不合法，整批一条也不写入（数据库保持原状）。
- 按传入顺序写入并记录入账顺序（`rowid` 递增），`arrived_at` 记到每条事件；返回入账条数。

### 3. `build_timeline(conn, order_id) -> dict`
- 该订单无任何事件抛 `UnknownOrder`。
- 事件按 `(at ASC, STAGE_RANK ASC, event_id ASC)` 排序重建时间线。
- `out_of_order`：按入账顺序（`rowid ASC`）遍历 `at`，若某条事件的 `at` **严格小于**此前已入账事件的最大 `at` 则为 `True`，否则 `False`（相等不算乱序）。
- 返回 `{"order_id", "stages", "out_of_order", "durations", "total_sec", "terminal"}`：
  - `stages`：排序后的阶段名列表（同阶段多次事件各占一项）。
  - `durations`：相邻两项 `{"from": 前一阶段, "to": 后一阶段, "sec": round(后.at - 前.at, 3)}` 的列表。
  - `total_sec = round(最后一项.at - 第一项.at, 3)`。
  - `terminal = stages[-1] in TERMINAL_STAGES`。

### 4. `stage_percentiles(conn, from_stage, to_stage, percentiles=(50, 90, 95, 99)) -> dict`
- `from_stage` / `to_stage` 不在 `STAGES` 抛 `InvalidStage`；任一 `p` 不在 `[0, 100]` 抛 `ValueError`。
- 对每个订单（按 `order_id` 升序）：在其时间线中找到 `from_stage` 首次出现的位置，取其后**第一个** `to_stage`（严格在 `from_stage` 之后），两者 `at` 之差作为一个样本；不满足的订单跳过。
- 无样本抛 `NoSamples`。
- 样本升序排序后按线性插值计算：`rank = (n - 1) * p / 100`，`lo = floor(rank)`，`hi = ceil(rank)`，`value = s[lo] + (s[hi] - s[lo]) * (rank - lo)`，四舍五入 3 位；返回 `{float(p): value}`（键为 `float`）。

### 5. `histogram(samples, bounds) -> dict`
- `bounds` 为空或非严格升序（出现 `>=`）抛 `ValueError`。
- 返回计数字典，键依次为 `'<=b0'`、`'(b0,b1]'`、…、`'>bn'`；整数边界不带 `.0`（如 `10.0 → '<=10'`），非整数原样（如 `10.5 → '<=10.5'`）。
- 上界含等号：`value <= b` 落入以 `b` 为上界的桶（如 `10.0` 落入 `'<=10'`，`10.01` 落入 `'(10,20]'`）；样本为空返回全 0。

### 6. `detect_stalled(conn, now, threshold_sec=1800.0) -> list`
- `threshold_sec <= 0` 抛 `ValueError`。
- 对每个订单取时间线最后一项的阶段；若 `terminal`（`DELIVERED`/`CANCELLED`）跳过；`age = now - last_at`，`age >= threshold_sec`（含等号）计入 `{"order_id", "stage", "age_sec": round(age, 3)}`。
- 结果按 `(-age_sec, order_id)` 排序。

### 7. `pipeline_snapshot(conn, now) -> dict`
- 未完成订单（最后阶段非 terminal）按最后阶段分组；只输出有未完成订单的阶段，按阶段名升序，每项 `{"open": 订单数, "oldest_age_sec": round(max(now - last_at), 3)}`。
- 返回 `{"stages": {...}, "total_open": 未完成订单总数, "stalled_orders": age >= 1800.0 的未完成订单数}`。

### 8. `AlertStateMachine(for_sec=60.0, cooldown_sec=300.0)`
- `for_sec < 0` 或 `cooldown_sec < 0` 抛 `ValueError`。
- `fingerprint = f'{name}:{json.dumps(labels or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))}'`（空 labels → `'{}'`，如 `latency:{}`、`latency:{"zone":"A"}`）。
- `observe(name, value, threshold, now, labels=None)` 返回 `'PENDING'` / `'FIRING'` / `'RESOLVED'` / `'NOOP'`：
  - `breach = value >= threshold`（含等号）。每个 fingerprint 初始状态 `OK`。
  - `breach` 且状态为 `OK` 或 `RESOLVED` → 转 `PENDING`，`pending_since = now`，返回 `'PENDING'`；
  - `breach` 且状态 `PENDING` → `now - pending_since >= for_sec` 时转 `FIRING`、`last_fired = now` 并返回 `'FIRING'`，否则 `'NOOP'`；
  - `breach` 且状态 `FIRING` → `now - last_fired >= cooldown_sec` 时再次返回 `'FIRING'` 并刷新 `last_fired`（重复提醒），否则 `'NOOP'`；
  - 非 `breach`：状态为 `PENDING` 或 `FIRING` → 转 `RESOLVED`、`pending_since = None` 并返回 `'RESOLVED'`；状态为 `OK`/`RESOLVED` 时置 `OK` 并返回 `'NOOP'`。
  - 只有 `PENDING`/`FIRING`/`RESOLVED` 写入 `history`：`{"at": now, "fingerprint": fp, "state": state}`（`NOOP` 不记录）。
- `snapshot()` 返回 `{fingerprint: {"state", "pending_since", "last_fired"}}`，按 fingerprint 升序。

### 9. `dedupe_alerts(alerts, window_sec=300.0) -> list`
- `window_sec <= 0` 抛 `ValueError`。
- `alerts` 为 `dict(at, fingerprint, severity)` 列表；按 `(at, fingerprint)` 升序排序（不修改入参）。
- 同一 `fingerprint` 与**上一次保留**的告警 `at` 之差严格小于 `window_sec` 则抑制；`>= window_sec` 则保留。返回保留的原始 dict 列表。

## 判分
```sh
HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v
```
判分包含：包级检查（`task.yaml` / 里程碑 DAG / `docs/run-telemetry.jsonl` / 变异报告 / 审计记录 / 来源许可 / 环境声明 / 文档无绝对路径）、参考解全量通过、空提交必须失败、变异测试全部被杀、`ruff` 与 `mypy` 0。

## 交付物
- `app/dispatch_observability.py` 实现全部接口与 SQLite 表结构
- `tests/test_outputs.py` 判分测试全部通过
- `scripts/run.sh` 一键复现 gates
