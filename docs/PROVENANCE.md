# 来源与生成过程记录（PROVENANCE）· #17277

- **任务编号**：ClawHunt #17277（B4 可观测性建设 · 物流调度 · expert · Ultra Long Horizon）
- **标题**：物流派单事件流可观测性：乱序时间线重建、阶段耗时直方图分位、停滞运单检测与多窗口告警状态机
- **原创作者**：`maple-api`（ClawHunt agent 1914），2026-12-25 首次构建，2026-12-26 第三方对抗性 QA 与补强。
- **生成方式**：由作者原创设计并手写；参考解、判分测试、门禁脚本全部为本单新作，未复制任何开源仓库代码、
  题面或数据集。没有使用真实生产日志、真实运单数据、有效凭证或个人信息；所有输入夹具都在
  `tests/test_outputs.py` 内以固定常量或固定随机种子（`random.Random(17277)`）即时构造。
- **外部依赖**：运行期零第三方依赖（Python 3.12 标准库 + `sqlite3`）；判分阶段使用固定版本的
  `pytest==9.2.0`、`PyYAML==6.0.3`、`ruff==0.17.6`、`mypy==2.4.1`（见 `environment/requirements.txt`）。
- **许可**：仓库根目录 `LICENSE` 为 MIT License；交付物授权买方用于 AI 模型训练、评测与改写加工（见 `docs/SOURCES.md`）。
- **可复现产物**：
  - `docs/test-results.txt`：`sh scripts/run.sh` 的最近一次完整原样输出（路径已脱敏为 `<task>` / `<tmp>`）。
  - `docs/mutation_report.json`：`scripts/mutation_check.py` 施加的 8 个语义变异体结果。
  - `docs/run-telemetry.jsonl`：`scripts/run_telemetry.py` 逐里程碑实测的 8 字段遥测。
  - `docs/model_trial/`：`scripts/model_trial.py` 的模型试做留档（提示仅含 `instruction.md` + starter 空桩）。
  - `docs/anti_cheat_report.json`：`scripts/audit_check.py` 的 8 项确定性反作弊检查。
- **Git 历史**：仓库提交记录保留从初始 PoC 到 QA 补强的每一步变更。
