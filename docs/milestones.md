# 里程碑拆解、依赖图与检查点 · #17277 物流派单事件流可观测性

## 子任务依赖图（Mermaid）
```mermaid
graph TD
    M1["M1 · 环境与表结构骨架"]
    M2["M2 · 事件入账与时间线重建"]
    M3["M3 · 阶段耗时分位与直方图"]
    M4["M4 · 停滞检测与管道快照"]
    M5["M5 · 告警状态机与去重抑制"]
    M6["M6 · 判分测试、变异、审计与文档"]
    M1 --> M2
    M2 --> M3
    M2 --> M4
    M1 --> M5
    M3 --> M6
    M4 --> M6
    M5 --> M6
```

## 里程碑检查点
| ID | 里程碑 | 依赖 | 预计(分) | 检查点 | 检查命令 |
| --- | --- | --- | ---: | --- | --- |
| M1 | 环境与表结构骨架 | — | 90 | task.yaml / instruction.md / validate_structure.py 通过 | `python3 scripts/validate_structure.py` |
| M2 | 事件入账与时间线重建 | M1 | 90 | InvalidStage、DuplicateEvent、整批原子性、同 at 按阶段序号与 event_id 排序、乱序到达 out_of_order=True、durations 与 total_sec | `pytest tests/test_outputs.py -k 'ingest or timeline' -q` |
| M3 | 阶段耗时分位与直方图 | M2 | 90 | 线性插值 50/90/95/99、NoSamples、边界含等号、非法 bounds、整数键格式 | `pytest tests/test_outputs.py -k 'percentile or histogram' -q` |
| M4 | 停滞检测与管道快照 | M2 | 90 | 1800 等号边界、terminal 跳过、排序、pipeline_snapshot open 与 oldest_age | `pytest tests/test_outputs.py -k 'stall or snapshot' -q` |
| M5 | 告警状态机与去重抑制 | M1 | 90 | PENDING→FIRING 等号边界、cooldown 重复提醒、RESOLVED、label 隔离、去重窗口严格小于、fingerprint 排序 | `pytest tests/test_outputs.py -k 'alert or dedupe' -q` |
| M6 | 判分测试、变异、审计与文档 | M3, M4, M5 | 150 | 空提交失败、参考解通过、8/8 变异被杀、ruff/mypy 0、反作弊审计通过 | `sh scripts/run.sh` |

## 遥测记录
- 字段：milestone_id, timestamp, started_at, finished_at, wait_ms, tokens_in, tokens_out, agent_turns
- 日志：`docs/run-telemetry.jsonl`（每次 `scripts/run.sh` 第 5 步由 `scripts/run_telemetry.py` 逐里程碑实测写入，缺失任一字段即校验失败）
- 说明：每个里程碑记录开始/结束时间戳、等待时长(wait_ms)与 token 用量；缺失任一字段检查点判失败。
- `wait_ms` = 该里程碑检查点命令的实测耗时（毫秒）；`tokens_in/tokens_out` 为确定性门禁运行时的模型调用 token（此门禁不调用模型，记 0；模型试做的 token 另记于 `docs/audit_record.json`）。
