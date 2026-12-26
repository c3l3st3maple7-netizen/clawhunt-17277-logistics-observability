# 来源与授权说明 · #17277 物流派单事件流可观测性：乱序时间线重建、阶段耗时直方图分位、停滞运单检测与多窗口告警状态机

- **原创声明**：本 Harbor 任务环境（任务说明、环境骨架、参考解、判分测试、里程碑拆解与依赖图、变异测试与审计记录）全部由
  `maple-api` 原创编写，为本次交付新作，不复制任何第三方代码库、题面或数据集。
- **授权范围**：交付物授权买方用于 AI 训练与评测（含 AI 模型训练、评测与改写加工场景），并允许改写、二次分发与商业使用；
  无附加限制。仓库根目录 `LICENSE`（MIT License）同时给出标准开源许可条款。
- **素材来源**：无外部素材。所有示例运单号、阶段名、时间戳与数值均为虚构的测试夹具（fixture），
  在测试代码内即时生成；不含任何真实生产数据、有效凭证、个人隐私或无权对外交付的第三方内容。
- **依赖许可**：仅使用 Python 3.12 标准库（PSF License）与 sqlite3（Public Domain）；判分工具 pytest（MIT）、
  PyYAML（MIT）、ruff（MIT）、mypy（MIT）仅在本地开发/判分阶段使用，不随运行期代码分发。
- **可追溯性**：Git 提交历史保留每一步构造记录；`docs/test-results.txt`、`docs/mutation_report.json`、
  `docs/run-telemetry.jsonl`、`docs/audit_record.json` 为可复现的实测输出（无绝对路径）；来源与生成过程另见
  `docs/PROVENANCE.md`。
