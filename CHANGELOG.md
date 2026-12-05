# FinAnalyst Agent 变更日志

原始结果、失败样本和复现实验保存在 `outputs/`。开发细节见 `git show 0dd9622:PROJECT_STATUS.md`。

## v0.14.0 · 2026-12-05

- 更新财务研究工作台和双语文档，加入实机截图和可直接阅读的同业报告。
- 自由提问默认使用实时 SEC，在问题中确认发行人。归档示例可从侧栏折叠区离线执行。
- 合并总收入与净销售、合同收入和其他收入按原始 10-K 概念区分。同一收入标签在同一申报和期间的金额冲突仍会拒绝。
- 沃尔玛 FY2026 以采集的 SEC 响应完成报告和浏览器下载，并对照原始 10-K。 [演示和复现](docs/demos.md)

## v0.13.0 · 功能冻结

- 研究启动前确认发行人及完整任务范围，歧义时提示选择。
- 约束合并、USD 和 10-K 口径，拒绝明确的分部、独立净销售及冲突标签。
- 缺失数值保留原因，可用指标继续导出，文件失败反映在交付状态。
- 区分 SEC 请求错误并限制重试，确定性任务无需模型配置。
- 提供 Microsoft 三年、Microsoft 与 Alphabet 比较、Apple FY2025 三个归档演示。
- Fastenal FY2025 已通过浏览器实时 SEC 目录搜索、取数和 HTML、Excel、JSON 下载验收。无法消歧的财年标签仍会明确拒绝。

## Phase 4 · Product Architecture

- **v0.12.2**。支持动态 SEC 公司发现、按发行人识别已申报财年、Streamlit 搜索和多公司报告。保留 v0.12.1 的 Windows 兼容补丁。[验证与边界](outputs/p4-ext-001/README.md)

- **v0.12.1**。Windows 使用 PEV 检查点时显示平台要求。测试显式读取 UTF-8，并在 Windows 拒绝创建符号链接时跳过对应测试。离线 CI 新增 Windows。

- **P4-E005-FIX · SYNC-035 后启动**。真实模型修复前复现了同题过度澄清。明确多财年、多指标及金额缩放约定，新增 JSON 结构、范围与覆盖拒绝诊断。修复后一次真实模型请求、820 Token，固定 SEC 归档核验完整。192/192 项自动化测试通过，四条历史路径 Benchmark v1 各 24/24。保留原始失败，实时 SEC 双公司核验通过，公开发布准备中。[证据](outputs/p4-e005-fix/README.md)
- **P4-E005 · SYNC-035**。总控批准本地发布候选验收，暂缓正式结项，启动发布前质量检查。
- **P4-E005 · SYNC-034 后启动**。交付双语 README、技术文档、归档 CLI、GitHub CI 及本地发布候选。从干净环境验证 190/190 项测试与归档演示，保留两次真实 DeepSeek 规划证据。GitHub 发布与许可证待确认。[证据](outputs/p4-e005/README.md)
- **P4-E004 · SYNC-034**。正式通过工程验收，达成 M14。189/189 项自动化测试通过，封存为 `v0.11-research-terminal`。[验收](outputs/p4-e004/README.md)
- **P4-E004 · SYNC-033 后启动**。交付本机 Streamlit 终端。独立标识归档及实时模式，复用财务核验结果、公司级覆盖与报告包。增加会话防重复执行及实际浏览器下载验证。[证据](outputs/p4-e004/README.md)
- **P4-E003 · SYNC-033**。正式通过工程验收，达成 M13。179/179 项自动化测试通过，封存为 `v0.10-research-report`。[验收](outputs/p4-e003/README.md)
- **P4-E003 · SYNC-032 后启动**。交付独立 HTML、按所选财年导出的原生 Excel 比较工作簿及版本化报告 JSON。数字、图表和结论来自同一份已核验数据。四条历史 Benchmark v1 回放通过。[证据](outputs/p4-e003/README.md)
- **P4-E002 · SYNC-032**。正式通过工程验收，达成 M12。171/171 项自动化测试通过，封存为 `v0.9-multi-company`。[验收](outputs/p4-e002/README.md)
- **P4-E002 · SYNC-031 后启动**。封存产品基线 `v0.8-product-core`。支持 MSFT、Alphabet 和 Apple 的完整财年及同业比较，原始 XBRL、10-K 和公司级交付状态可追溯。真实捕获后的双公司研究及 Apple 直连通过，双公司连续直连的失败记录保留。[证据](outputs/p4-e002/README.md)

- **MAINT-001 · SYNC-031**：正式通过维护验收。总控完整核对 51 行状态快照，确认关键项目状态及历史索引得到保留。本地状态为唯一权威，项目来源只保留最新版副本。本任务不计入核心工程任务。
- **P4-E001 · SYNC-031**：解除 SYNC-030 的条件性验收，正式通过工程验收。引入 `run_research()`，默认 `pev-assisted`，核对财年、指标与交付并标记部分完成。累计 158/158 项自动化测试通过，四条历史路径和产品路径 Benchmark v1 各 24/24，核心工程任务正式验收累计 22/27。[架构](docs/product-architecture.md)

## Phase 3 · Reliability & Evaluation

| 任务 | 总控 | 变更及证据 |
| --- | --- | --- |
| P3-E006 | SYNC-029 | M11 与 Phase 3 工程结项。Assisted PEV v1 7/7，v2 15/16。h03 原失败记录保留。[E006](outputs/p3-e006/README.md) |
| P3-E005 | SYNC-027 | M10，加入受限 LLM 辅助规划。v2 首次留出集中 h03、h04 失败，保留原始证据。[E005](outputs/p3-e005/README.md) |
| P3-E004 | SYNC-026 | M09，确定性 PEV SQLite 检查点与恢复，恢复专项 10/10。[E004](outputs/p3-e004/README.md) |
| P3-E003 | SYNC-025 | M08，Planner–Executor–Verifier 架构和基于财务证据的核验。[E003](outputs/p3-e003/README.md) |
| P3-E002 | SYNC-023 | M07，加入 LangGraph，保留自研 Harness。[E002](outputs/p3-e002/README.md) |
| P3-E001 | SYNC-022 | 建立 Benchmark v1，保留题集、评分与失败样本。[E001](outputs/p3-e001/README.md) |

## Phase 2 · Agent Harness

- **P2-A005，SYNC-019 / SYNC-020**：完成核心任务验收，Phase 2 工程结项，92 项自动化测试通过。[A005 证据](outputs/p2-a005/README.md)
- **P2-A004，SYNC-018 后启动**：建立版本化日志、有限重试和部分成果保留。
- **P2-A002 / P2-A003，SYNC-016 / SYNC-017**：从单轮工具调用扩展到受预算约束的 Agent Loop。
- **P2-A001**：接入统一模型接口并完成 DeepSeek 真实联调。

## Phase 1 · Financial Research

- **P1-D001 至 P1-D004**：建立微软完整财年 SEC 数据读取与三表核对。
- **P1-F001 至 P1-F003**：完成指标计算、统一入口、JSON v1 和集成验证。
- **P1-R001**：导出可计算、可追溯的 Excel 工作簿并完成独立打开验证。结项时 41 项自动化测试通过。Mac 冻结窗格修复后来纳入 Phase 2 回归基线。
