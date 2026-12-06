# FinAnalyst Agent 系统架构

[English overview](architecture.md) · [指标定义](financial-metrics.md) · [报告与复现](demos.md)

![架构从 Streamlit 和 CLI 请求开始，经过发行人和范围确认，分别走规则或 DeepSeek 辅助规划。计划经校验后驱动发行人级的 PEV 取数、计算与核验，最终生成工作台和报告。](images/architecture-zh.svg)

这份文档描述 v0.14.0 的公开研究路径。CLI 和 Streamlit 都进入 `run_research()`，使用默认的 `pev-assisted`。沿下表可以从用户问题追踪到报告交付。

| 入口或阶段 | 当前实现 |
| --- | --- |
| 提交研究 | Streamlit 将问题和控件状态转换成 `Request`，CLI 通过 `--llm-agent-prompt` 提交问题。[streamlit_app.py](../streamlit_app.py#L446) · [research_terminal.py](../finanalyst_agent/research_terminal.py) · [__main__.py](../finanalyst_agent/__main__.py) |
| 确认范围 | `run_research()` 确认发行人并按 CIK 去重，检查币种、合并范围及独立收入项等约束。未知或有歧义的主体会要求澄清。已确认 CIK 可通过 Submissions 核实身份，必要时才查询公司目录。[research.py](../finanalyst_agent/research.py#L40) · [issuers.py](../finanalyst_agent/issuers.py) · [research_plan.py](../finanalyst_agent/research_plan.py) |
| 规划与编排 | `route_request()` 决定规则快路径或模型辅助路径。通过校验的 `ResearchPlan` 固定财年、指标和交付方式。报告路径先生成共享计划，再以各发行人的上下文调用 LangGraph PEV。可直接处理的单公司非报告请求也有 PEV 入口。[assisted_planner.py](../finanalyst_agent/assisted_planner.py) · [peer_research.py](../finanalyst_agent/peer_research.py#L18) · [pev_harness.py](../finanalyst_agent/pev_harness.py) |
| 取数与计算 | `financial_tools.py` 提供限定在已确认发行人内的财务工具。实时读取 SEC Submissions 与 Company Facts，归档读取随仓库提供的分析快照。两种数据入口都进入确定性核验。[financial_tools.py](../finanalyst_agent/financial_tools.py) · [edgar.py](../finanalyst_agent/edgar.py) · [research_archive.py](../finanalyst_agent/research_archive.py) · [financial_engine.py](../finanalyst_agent/financial_engine.py) |
| 核验与交付 | `VerifiedAnalysis` 为报告提供财年、结果、来源及缺失原因。先检查单公司覆盖，再汇总任务覆盖。HTML、Excel 和 JSON 共享报告数据，终端用报告 JSON 构建指标卡、表格和 Altair 图。[finance_verification.py](../finanalyst_agent/finance_verification.py) · [task_coverage.py](../finanalyst_agent/task_coverage.py) · [research_report.py](../finanalyst_agent/research_report.py) |

## 规划权限和边界

明确且已覆盖的问题由规则解析，可在没有模型 Key 的情况下执行。需要语义拆解的实时问题可由配置好的 DeepSeek 返回一份 JSON 计划提案。模型接收研究问题和允许范围，工具调用、财务取数、计算、核验与报告都由本地程序完成。计划校验包括结构、允许的指标、财年、交付类型，以及显式需求是否遗漏。越界、歧义或模型失败会产生原因明确的结果，经校验通过才执行财务工具。归档示例使用可由规则处理的问题。

## 财务契约

- **选择原始申报。** Submissions 提供原始 Form 10-K 的 accession 和报告期末。Company Facts 提供全发行人层面的标准标签。适配器按发行人、USD 单位、原 accession 和精确期间选择数据。流量按完整起止日匹配，余额按时点匹配。财年标签随发行人披露，支持可以确认的 52/53 周年度。无法确认的财年元数据会留下缺口或停止分析。后续修订、重述和比较列不会自动替换原始值。
- **区分收入口径。** 动态发行人优先使用同一原始合并年报中的 `us-gaap:Revenues`。合同收入、净销售额与其他收入是独立的申报概念。没有总收入标签时，合同收入只有在可用事实未显示不同口径时才可使用。跨财年混用标签需要原始申报内总收入与合同收入的金额一致作为佐证，否则保留缺失。所用收入标签在同一申报、同一期间存在不同金额时触发安全拒绝。Company Facts 对自定义标签、维度和报表行层级的证据有限。[标签选择源码](../finanalyst_agent/edgar.py#L383) · [SEC API 文档](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- **计算与展示。** 整数美元用于原始金额，计算使用十进制。营业利润率等使用所选总收入口径，增长率要求相邻有效期间和可比较的分母。毛利的销售基准无法与总收入对齐时，毛利率留空。现金资本支出是购建 PP&E 的现金付款，自由现金流为经营现金流减去该付款。缺失值保留为 `null` 并附原因，图表保留缺口。[完整指标定义](financial-metrics.md)

## 如何约束交付

`read_evidence()` 检查发行人、实际日期、财务口径及来源，使用已取出的底层报表输入重算指标。PEV 核验阶段对照数据检查生成的财务主张，限制长度和执行预算。能够交付的公司和指标保留其证据，数据缺失、口径冲突和文件生成失败进入覆盖状态。部分完成标明具体缺口，无法完成的请求保留诊断。独立财务验证则另外查看原始 10-K 的实际报表行和金额，或从这些金额独立复算选定结果。内部同源复算检验计算一致性，原始报表对账提供独立的口径与金额证据。[选定报告、复现步骤及原始申报](demos.md)

## 数据模式和运行边界

- **实时。** 通过 SEC 读取申报资料。有效的 User-Agent 联系信息用于请求。超时、连接错误、429 和部分 5xx 可有限重试，遵守支持的 `Retry-After` 等待与客户端限速。权限、配置或解析错误独立报告。实时失败不会切换至归档。
- **归档。** 由明确载入并原样提交的工作台示例或 CLI 的 `--archived` 选择，覆盖微软、Alphabet 和苹果。归档分析快照仍需通过核验。沃尔玛展示属于真实 SEC 响应回放验收，未纳入应用的内置归档预设。
- **已验证范围。** Fastenal FY2025 完成过实时目录到下载验收，其他动态发行人的验证以选定报告和回放为界。归档与实时研究均受完整财年、US GAAP、USD、合并报表和行业口径限制。Streamlit 通过会话复用已完成结果。跨进程检查点恢复仅覆盖 macOS/Linux 上显式启用的历史微软确定性 PEV CLI 路径。

[历史实验与复现](evaluation.md)保留冻结数据、原评分及失败样本，适用于各自的实验条件。
