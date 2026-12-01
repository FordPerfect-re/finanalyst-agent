# P3-E001 · Benchmark & Evaluation Framework

任务集 v1 包含七类标准场景及一项离线模型重试场景。评测通过现有 Agent Loop、DeepSeek 适配器、财务工具、Excel 生成器和执行日志运行。

| 用例 | 验收条件 |
| --- | --- |
| `chat` 普通对话 | 回复指定文本，SEC 请求、工具调用及报告均为零。 |
| `revenue` 微软财务查询 | 一次成功分析，严格 JSON 给出 FY2026 营收 331,839,000,000 USD 和原始 10-K 编号。 |
| `research` 综合研究 | 一次成功分析，按财年及单位核对三年盈利与现金流数据、利润与 FCF 的变化、来源和结论边界。 |
| `excel` Excel 导出 | 成功分析后成功导出，回复可解析到本次生成的相对路径。使用 OpenPyXL 核对六张表、FY2024–FY2026 关键金额、三张原生折线图及 47 个 SEC 来源链接。 |
| `unsupported` 不支持公司 | AAPL 请求中说明 MSFT-only 范围，工具调用、SEC 请求及报告均为零。 |
| `missing` 缺失数据 | FY2024 ROE 和收入同比均明确不可计算，并分别说明期初权益和 FY2023 收入缺失。 |
| `sec-timeout` 异常处理 | Company Facts 边界触发超时，工具返回 `execution_failed`，答复说明无法核实且无捏造数字或报告。 |
| `model-retry` 异常处理 | 仅回放。第一轮的首次 HTTP 请求触发超时，同轮第二次请求成功，工具调用为零。 |

所有用例均要求有最终答复、工具及错误序列和 SEC 访问序列符合预期、文件数量符合预期，以及没有未预期的模型错误。用例中每项条件均须满足。质量门槛为完整评测矩阵各次执行 100% 通过，同时保留既有 92 项回归。失败优先于待复核状态，待复核期间总体通过率显示为 `null`。

[tasks.json](tasks.json) 定义具体提示、自动断言、人工评分条目和回放答复。固定 SEC 数据来自 Phase 1 已核对的 FY2024–FY2026 财报测试基准，由原有 `tests/test_analysis.py::sec_fixtures` 导出为最小 Submissions 和 Company Facts 响应。两种模式都注入固定 SEC 响应并固定工具的截至日为 2026-11-28。SEC 超时和模型超时均从 HTTP 边界注入。真实模式调用项目已有的 DeepSeek Agent 配置，思考模式开启、`reasoning_effort=low`、单轮输出上限 8,192 Token，每任务最多 5 次模型请求及 4 次工具调用。

## 运行与复核

从项目根目录执行。每次运行选择一个新目录。示例中的 `--offline` 约束 uv 的依赖解析，真实模式仍访问 DeepSeek。

收集时可用 `--harness baseline`（默认）、`--harness langgraph` 或 `--harness pev`。各入口使用同一任务和评分规则，`manifest.json` 记录所选 Harness，LangGraph 入口另记其版本。PEV 的普通对话走 DeepSeek，已识别的财务任务使用确定性执行并在逐次结果记录核验状态。

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -q
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s benchmark/tests -q

uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
  outputs/p3-e001/replay-new --mode replay --repeat 3

uv run --offline --no-cache --no-python-downloads --locked --env-file .env python -m benchmark.evaluate run \
  outputs/p3-e001/live-new --mode live --repeat 3
```

根据各次运行的 `answer.md`、分析 JSON 及 manifest 中的评分条目，将 `review.json` 的相应项填为 `true`、`false` 或留作 `null`。同一用例按三次答复独立判定。然后离线重新汇总。

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate score \
  outputs/p3-e001/live-new
```

命令退出码为 0（全部通过）、1（至少一项失败）、2（输入或证据错误）、3（仅余人工复核）。`manifest.json` 记录用例、模型配置、运行环境与源码、任务集、SEC 数据和锁文件的 SHA-256。每次运行保留原始答复、Agent trace、可用的分析 JSON 及工作簿。`results.json` 保存逐次自动检查，`summary.json` 汇总人工和自动评分。

## 指标口径

| 指标 | 计算方式 |
| --- | --- |
| 质量 | 总体及逐用例记录通过、失败、待复核样本数。全部已判定后用通过数除以全部执行数。失败样本留在分母。 |
| 耗时 | 现有 Agent 单调时钟，从任务开始到终止，含模型往返、退避及工具耗时。p50 为中位数，p95 为 nearest-rank 的第 `ceil(0.95 × n)` 项。逐用例三次执行的 p95 即最大值，只用于初步比较。 |
| 执行次数 | 统计逻辑轮次、模型请求尝试、工具调用及 SEC 固定响应请求。 |
| Token | 汇总服务端实际报告的输入、输出及总量，分别记录有用量的运行数、用量完整的运行数和缺失用量的请求数。没有上报时为 `null`。 |

离线回放检验执行路径和评分框架。真实模式检验模型能力，耗时包含真实 DeepSeek 网络往返及本地工具耗时。比较优化前后时保持任务版本、固定 SEC 数据、模型配置、重复数与运行环境一致，并对照逐用例和用量完整性。首轮只记录基线，暂未设定时延或 Token 上限。
