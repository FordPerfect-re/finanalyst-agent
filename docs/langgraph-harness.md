# P3-E002 · LangGraph Orchestration Migration

LangGraph 1.2.24 由 uv 锁定。CLI 默认使用自研 Harness，`--agent-harness langgraph` 选择图编排。两个入口都返回同一个 `AgentResult`，由现有 CLI 处理退出码和安全日志。[LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) · [LangGraph 1.2.24](https://pypi.org/project/langgraph/1.2.24/)

## 图结构

```mermaid
flowchart TD
    A([START]) --> M[Model Node]
    M -->|工具批次已通过检查| T[Tool Execution Node]
    M -->|最终答复、预算耗尽或模型错误| F[Finalize Node]
    T -->|工具结果记录完成| M
    T -->|工具结果 ID 不匹配| F
    F --> Z([END])
```

- **Graph State** 保存本次运行的对话历史、请求尝试、工具执行、已使用调用 ID、待执行工具批次和终止信息。图编译一次。每次调用传入独立状态，CLI 和 Benchmark 为每项任务创建新的 Tool Registry。模型、Registry 和输入提示通过 LangGraph Runtime context 传递。
- **Model Node** 调用原 DeepSeek 适配器，重试时复用同一轮历史。最多重试两次，重试计入任务的模型请求预算。收到工具批次后，先检查模型轮次、剩余请求、批次大小和调用 ID，再由条件边选出下一节点。
- **Tool Execution Node** 按模型给出的顺序调用原 Registry，并将结果按调用 ID 写回历史。已成功的 MSFT 分析和 Excel 路径由该任务的 Registry 缓存。不同 ID 的重复请求仍保留各自的结果记录，实际 SEC 读取和工作簿生成分别只发生一次。失败工具按照原规则可由模型重新请求。
- **Finalize Node** 生成原有终止状态。最终回复失败且已有成功工具时保留 `partial_success`，CLI 将分析 JSON 写入运行目录，并返回已生成的 Excel 路径。现有安全日志只写限额、事件、用量和产物引用。图不配置 Checkpoint 或节点重试，LangSmith 追踪在调用期间显式关闭。

自研 Harness 和 StateGraph 各自控制循环和路由，共用预算校验、有限模型重试、调用 ID 校验、工具执行及结果生成。图的步数上限由模型预算派生。默认配置为最多 5 个逻辑轮次、5 次模型请求、4 次工具调用。本轮只迁移编排。

## 运行

```bash
uv sync --locked

LLM_PROVIDER=deepseek uv run --locked --env-file .env python -m finanalyst_agent \
  --agent-harness baseline --llm-agent-prompt '请只回复：你好，今天见！'

LLM_PROVIDER=deepseek uv run --locked --env-file .env python -m finanalyst_agent \
  --agent-harness langgraph --llm-agent-prompt '请只回复：你好，今天见！'

uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -q
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s benchmark/tests -q
```

Benchmark v1 的 `run` 支持 `--harness baseline` 和 `--harness langgraph`，默认 `baseline`。`score` 继续读取原有证据及评分文件。详见 [Benchmark 使用说明](../benchmark/README.md)及[迁移验收记录](../outputs/p3-e002/README.md)。

## P3-E003 · Planner–Executor–Verifier

使用 `--agent-harness pev` 选择 PEV。自研入口 `baseline` 仍为默认，P3-E002 的 `langgraph` 入口继续可用。

```mermaid
flowchart TD
    S([START]) --> P[Planner]
    P -->|普通对话或已识别的 MSFT 财务任务| E[Executor]
    P -->|超出支持范围或需澄清| F[Finalize]
    E -->|已有财务证据| V[Verification]
    E -->|普通对话答复或取数失败| F
    V -->|结构化陈述通过| D[Delivery]
    V -->|首次陈述失败| R[Repair]
    R -->|基于同一份证据重建| V
    V -->|来源无法核对或修正后仍失败| F
    R -->|无法重建| F
    D --> F --> Z([END])
```

Planner 在调用工具前解析公司、任务类型、完整财年、指标、金额单位及 Excel 交付方式。未明确财年的单项查询使用可得的最新完整财年，研究和报告使用本次分析覆盖的完整财年。遇到范围不明确的财务请求时引导用户明确指标和财年。普通对话走原 DeepSeek 适配器，用同一请求预算和重试政策。

财务 Executor 调用一次原 Tool Registry。Verification 核对 SEC 申报编号和链接、报表期间、指标与来源，并从原始报表事实复用 Financial Engine 复算派生指标。输出陈述记录数值、单位、财年或对比端点、缺失原因和申报编号。对完整美元要求精确匹配。缩放金额、百分比及倍数可接受精确值或正确舍入到小数点后两位的值。通用渲染器从核验通过的字段生成表格、端点变化和 FCF 算术分解，任意自然语言归因不进入这条输出路径。

首次陈述校验失败可用同一份有效证据重建一次。修正不新增模型请求或 SEC 取数。核验失败或预算用尽时，答复标明未验证，若已有有效分析则以 `partial_success` 保留。无效来源数据不作为可恢复成果。SEC 超时直接返回无法核实，trace 记录 `sec_timeout`。Benchmark 对兼容的 `execution_failed` 按原规则评分。Excel 导出位于核验之后，沿用现有生成器的全财年工作簿。要求单独导出子区间时会说明限制。

本版限定在已识别的 MSFT 历史年度任务。财务列和算术通过确定性核验。它没有自动证明自由文本中的因果关系。详见[验收证据与命令](../outputs/p3-e003/README.md)。

## P3-E004 · Checkpoint & Recovery

持久化入口沿用 PEV 财务图。每项任务以 UUID 作为 LangGraph `thread_id`，在独立目录中通过 `SqliteSaver` 同步写入节点检查点。目录权限为 0700，SQLite 文件权限为 0600。使用项目类型白名单解码，禁用 pickle 和云端追踪。只在运行时传入 SEC 联系信息，持久化的是结构化计划、公开财务证据、预算、报告路径及安全错误码。[LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence) · [SqliteSaver API](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/SqliteSaver)

```bash
uv run --locked python -m finanalyst_agent --agent-harness pev \
  --checkpoint-dir .finanalyst-checkpoints --pause-after analysis \
  --sec-user-agent '姓名 联系邮箱' \
  --llm-agent-prompt '请为微软最近三个完整财年生成 Excel 工作簿，只回复路径。'

uv run --locked python -m finanalyst_agent --checkpoint-status <任务ID>
uv run --locked python -m finanalyst_agent --resume-task <任务ID>
```

任务 ID 在开始运行时写入 stderr，暂停和完成时也写入 JSON。启动端可选 `--checkpoint-tool-budget`，恢复使用已存预算。若恢复可能需要首次联系 SEC，可再次传入 `--sec-user-agent` 或设置 `SEC_USER_AGENT`。省略 `--pause-after` 时运行至结束，`analysis`、`verification`、`report` 可用于分段交接。自定义检查点目录时，查询和恢复使用同一个 `--checkpoint-dir`。

工具执行前先在 SQLite 写入调用记录，完成时记下结果。若进程在图检查点落盘前退出，恢复从工具记录复用已保存的分析。Excel 使用固定的任务内路径及原子写入，记录报告的 SHA-256。若原子写入完成后才中断，恢复会核验该文件并沿用。若请求已发起而结果未知且没有可复用成果，恢复终止该调用，保留 `interrupted_tool` 供审计。缺失或损坏的报告会明确报错。已生成的分析和原有 `partial_success` 仍可通过安全 trace 保存。

本轮持久化范围为确定性 MSFT 财务任务，实际模型调用数为零。普通对话、原 `baseline` 和 `langgraph` 入口继续按各自方式运行。任务文件锁用于避免同一任务的并行写入。跨主机迁移和多任务并发恢复暂缓。见[恢复证据](../outputs/p3-e004/README.md)。

## P3-E005 · LLM 辅助研究规划

`--agent-harness pev-assisted` 启用新增路由。明确的标准财务任务沿用 PEV 规则，普通对话沿用 DeepSeek 对话接口，明确超范围的请求直接说明限制。可由现有指标完成但规则难以解析的 MSFT 请求只调用一次 JSON 规划轮次。传输内容为原请求、字段合同、可用指标、少量公式及本地解析出的显式年度。规划器不接收财务数据或可调用工具。输出上限为 512 Token，模型网络重试沿用任务预算。[DeepSeek JSON Output](https://api-docs.deepseek.com/guides/json_mode/)

本地校验固定 JSON 字段和类型、MSFT、用户指定的财年、指标白名单、单位和 Excel 意图。无效计划令任务以未验证状态结束。财务执行和验收继续使用原 Executor、Verifier 和 Workbook Generator。运行日志只记录路线、校验通过的计划、输入字节数和原有用量字段。Checkpoint 继续通过 `--agent-harness pev` 使用，`pev-assisted` 为进程内运行。

留出集记录了复合任务被误判为快速路径和双交付计划被校验拦截的情况。见[泛化评测](../outputs/p3-e005/README.md)。
