# P4-E001 · Product Architecture Integration

## P4-E004 · Streamlit 研究终端

`streamlit_app.py` 使用 `run_research()` 和 P4-E003 报告包。表单将自然语言与可选的公司、财年、指标主题组合，发现明确的公司或财年冲突时在提交前显示原因。图表使用报告 JSON 的指标和单位，实际财务期间显示在表格及图表提示中。来源面板复用 SEC 10-K 链接、申报编号及原始 XBRL 事实。

归档模式使用 P4-E002 的三家公司 SEC 分析快照，经同一 Verifier 重新核验后展示和导出。归档模式运行规则可直接识别的请求，模型请求为零。实时模式从 SEC 取数，需要 `SEC_USER_AGENT`。取数失败或缺失时按实际状态呈现。复杂实时任务沿用受预算约束的 DeepSeek 计划。模式记入界面、报告文件及可下载的执行记录。

会话保存上次提交的任务和报告字节。表单编辑、切换面板、下载或重复提交同一任务会复用当前结果。执行期间的重运行排队，结果在下一次页面更新前写入会话。需要再次取数时可重新执行上次任务。各浏览器会话独立，整页刷新会重置会话。[Streamlit 会话状态](https://docs.streamlit.io/develop/api-reference/caching-and-state/st.session_state) · [重运行配置](https://docs.streamlit.io/develop/api-reference/configuration/config.toml)

从仓库根目录安装和启动。默认页面绑定到本机回环地址。

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

实时模式的环境变量、验证口径、浏览器截图及下载文件见[验收记录](../outputs/p4-e004/README.md)。

## P4-E003 · 研究报告与可视化

`run_research()` 可接收 `report_formats=("html", "excel")` 和 `report_root`。自然语言请求 HTML 或比较工作簿也能进入相同入口。现有单独 Excel 导出入口兼容历史 Harness 和逐公司完整窗口格式。CLI 示例使用一次任务完成比较和三个文件的交付。

```bash
uv run --locked python -m finanalyst_agent \
  --llm-agent-prompt "比较微软与 Alphabet FY2024–FY2025" \
  --report-format html --report-format excel --report-dir outputs/research
```

实时取数需配置 `SEC_USER_AGENT`。规则可执行的报告计划无需模型。复杂请求继续使用受限 DeepSeek 规划。核验成功后，PEV 交付所选财年、结构化指标与原始事实。报告层直接读取该交付，统一输出三种格式。报告范围支持各公司当前最近三个完整财年及其中指定的年份。前期 10-K 仅用于已经核验的增长率或期初余额时，会在数据来源标注为计算上下文。

`ResearchResult.bundle` 含 `schema_version`、`artifacts` 和 `missing_formats`。每个文件包含稳定格式标识、媒体类型和绝对路径。随附的 `report-data.json` 用整美元整数及完整精度的比率字符串记录数值，同时含公司级覆盖、赋空原因、期间、申报编号、原始 XBRL 事实、图表规格和结论。机器可读清单采用同目录相对文件名，供后续界面加载。HTML 使用内联样式和图表，可离线打开。Excel 使用原生图表和数值单元格，比例按 Excel 的 15 位有效数字输出。

报告只绘制有核验值的点。不同财年无法日历对齐时按实际期间并列，注明比较限制。正文结论用所选值计算同比之外的端点变动、利润率差及 FCF 的算术关系。公司或年份缺失时保留可用数据，文件生成失败时保留成功文件并报告缺失格式。[验收与复现](../outputs/p4-e003/README.md)

## P4-E002 · 多公司与同业比较

产品入口 `run_research()` 根据自然语言中的公司别名选择 MSFT、Alphabet 与 Apple。GOOG 与 GOOGL 同属 Alphabet，一次任务只取该合并发行人的一套数据。独立数据接口为 `analysis.analyze_company(symbol, user_agent)`。历史 Harness、Benchmark 和 SQLite 恢复仍保留既有 MSFT 入口。

SEC Data Engine 严格匹配发行人 CIK、原始 10-K accession、USD 以及完整财年的 XBRL 上下文。微软财年末为 6 月 30 日，Alphabet 为 12 月 31 日，Apple 为 9 月最后一个星期六。Apple 日历支持 52/53 周，YoY、期初余额和现金流使用实际日期。Alphabet 营收沿用每份原始申报采用的标签。毛利润由营业收入减营业成本计算，仅在指标、正文和工作簿中作为计算值呈现。

同业任务共享一套指标、金额单位和期间选取规则。规则无法解析时使用一次受限 Assisted PEV 规划。各公司分别取数、核验并缓存，模型与工具预算由任务共享。正文按实际财务期间并列并附链接。绝对 FY 请求保留可验证的年份，逐公司列出缺失。公司级结果位于 `run.coverage.companies`，包括财政期间、已交付指标及失败原因。部分成功可在日志中恢复已验证的公司数据。

P4-E002 的公司范围为三家发行人，时间窗口为各自最近三个完整财年。该版本还提供按公司分别导出的完整窗口 Excel 工作簿。SQLite 恢复仅用于确定性 MSFT PEV。数据源及运行记录见 [P4-E002 验收](../outputs/p4-e002/README.md)。

## P4-E001 基础架构

SYNC-029 批准 P3-E006 工程验收及 Phase 3 工程结项，达成 M11。原始评测及复现脚本封存在本地标签 `v0.7-evaluated-agent`。参阅 [E006 完整报告](../outputs/p3-e006/README.md)。

## 产品入口

`finanalyst_agent.research.run_research()` 供 CLI 和未来的 UI 使用。每次调用创建自己的工具注册表和分析缓存。结果提供 Harness、运行状态、答复、任务覆盖和本地报告路径。调用方可传入模型、SEC 联系信息、可信的报告目录和执行预算。传入报告目录后才开放 Excel 工具。P4-E001 的范围为 MSFT 与 SEC 已披露的最近三个完整财年。

```python
from pathlib import Path
from finanalyst_agent.research import run_research

result = run_research(
    "请给出微软最近两个完整财年的营收",
    sec_user_agent=sec_contact,
    report_root=Path("outputs/agent"),
)
print(result.status, result.run.coverage, result.reports)
```

`--llm-agent-prompt` 默认使用 `pev-assisted`。`--agent-harness baseline|langgraph|pev` 保留历史执行方式。历史入口的覆盖字段为 `not_checked`。选择 `pev-assisted` 时，CLI 和统一接口启用产品覆盖。Benchmark 原有入口默认使用历史合同，加入 `--product-coverage` 可使用同一 Benchmark v1 检查产品路径。

## 任务覆盖和交付

1. 本地提取可识别的明确财年、近期财年数量、指标、正文和 Excel 要求。已有规则能覆盖的请求走快速路径。有指标缺口或独立附加要求时，改用受预算约束的 JSON 规划。模型仅接收请求和计划约束。
2. SEC 取数前核对规划是否覆盖已识别的要求。财年、指标、交付形式或对账遗漏会中止执行并标记未满足的条目。未经识别的自然语言仍依赖模型判断。模型应在无法表示子任务时请求澄清或拒绝规划。
3. 使用现有 Verifier 核对实际财年、声明值、缺失原因和 SEC 来源。报告包支持在已核验窗口内按所选财年导出。沿用 P4-E001 单独 Excel 工具的调用按完整窗口导出。联合交付要求核验正文和已生成工作簿。
4. 产品任务结果 `completed`、`partial_success` 和 `incomplete` 与覆盖字段配套。不可计算的指标、导出失败、范围超出和计划缺口保留明确状态。CLI 对未完成或部分完成返回非零退出码。运行轨迹同时保留历史执行状态及产品任务状态。

SQLite 检查点、暂停和恢复仍使用显式的 `--agent-harness pev --checkpoint-dir` 确定性财务路径。产品默认入口暂无辅助规划断点恢复。报告架构目前供后续多公司和 Streamlit 开发复用。

## 回归证据

- E006 v2 原始评分维持 15/16，h03 的指标遗漏和 E005 h04 首次联合交付失败完整保留。P4-E001 读取冻结提示并加入改写回归，覆盖规划漏项、正文与工作簿联合交付、财年遗漏、缺数、超时和报告范围不足。回归使用固定 SEC 数据与模拟规划响应。这些样本参与了修复。
- Benchmark v1 既有四架构及产品覆盖模式复用同一题集和冻结评分。核对需要人工判定的答复与归档答复逐字节一致后，才复用原判定。
- 2026-11-29 完成五条路径各 24/24 的离线回放。原 146 项与新增 12 项测试全部通过。

运行产品模式 v1 回放时，在新目录中收集证据。评分沿用归档规则。

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
  outputs/p4-e001-replay/v1-replay/pev-assisted --mode replay --harness pev-assisted --product-coverage --repeat 3
uv run --offline --no-cache --no-python-downloads --locked python -c \
  'from pathlib import Path; from benchmark.compare_report import v1_summary; print(v1_summary(Path("outputs/p4-e001-replay"), "v1-replay", "pev-assisted"))'
```
