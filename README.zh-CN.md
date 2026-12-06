# FinAnalyst Agent

[English](README.md) · **简体中文**

基于 SEC EDGAR 原始申报的财务研究终端，支持历史财年分析、同业比较与来源追溯。

[![离线 CI](https://github.com/FordPerfect-re/finanalyst-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/FordPerfect-re/finanalyst-agent/actions/workflows/ci.yml) · [发布版 v0.14.0](https://github.com/FordPerfect-re/finanalyst-agent/releases/tag/v0.14.0) · [MIT 许可证](LICENSE)

## 界面预览

### 首页

![FinAnalyst 首页显示研究问题、配置和归档示例入口](docs/images/research-home.jpg)

### 研究示例

![FinAnalyst 工作台比较微软与 Alphabet，显示 FY2025 指标、营收趋势和自由现金流](docs/images/research-workbench.jpg)

## 在线报告示例

打开[静态报告展示页](https://fordperfect-re.github.io/finanalyst-agent/)，或直接阅读[微软与 Alphabet FY2024–FY2025 HTML 报告](https://fordperfect-re.github.io/finanalyst-agent/reports/peer.html)。展示页提供已生成的研究报告。[复现步骤与下载](docs/demos.md)

## 核心功能

- **研究范围确认。** 用自然语言提问，明确发行人、财年和指标。常规请求使用规则，复杂实时请求可使用受限的模型辅助规划。
- **申报来源可追溯。** 查看实际报告期间、原始 10-K、申报编号及 XBRL 标签。
- **确定性财务计算。** 按公开定义计算利润率和现金流，按各公司披露的完整财年比较，并显示数据缺失。
- **结构化报告。** 从同一份结果导出 HTML、Excel 和 JSON，同时保留交付范围及财报来源。

## 真实研究案例

| 归档案例 | 研究结果 |
| --- | --- |
| 微软 FY2024–FY2026 | 经营现金流从 1,185.48 亿美元升至 1,829.35 亿美元，自由现金流从 740.71 亿美元降至 669.87 亿美元。 |
| 微软与 Alphabet FY2024–FY2025 | 微软 FY2025 截至 6 月 30 日，Alphabet 截至 12 月 31 日。两家公司的自由现金流分别为 716.11 亿和 732.66 亿美元。 |
| 苹果 FY2025 | 苹果披露截至 2025 年 9 月 27 日的 52 周财年，营业收入为 4,161.61 亿美元。 |

[查看复现步骤及原始财报](docs/demos.md)。

## 快速开始

安装 uv 后，在仓库根目录运行以下命令。锁定环境使用 Python 3.12。

```sh
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

打开[本机终端](http://127.0.0.1:8514)。离线体验时，展开「归档研究示例」，选择「微软与 Alphabet」，再点击「执行研究」。从示例区载入并保持原问题时，使用归档数据。

终端默认使用实时 SEC，请在问题中写明每家公司的名称、股票代码或 CIK。首次需要配置时，填写 ASCII 姓名或机构及有效邮箱。终端向 SEC 请求 EDGAR 数据时会附上此联系信息。CLI 可按[环境模板](.env.example)在 `.env` 设置 `SEC_USER_AGENT`。辅助规划另外使用 `LLM_PROVIDER=deepseek` 和 `DEEPSEEK_API_KEY`，规则可处理的研究任务无需模型配置。

## 系统架构

![FinAnalyst 五层架构，从发行人与范围确认、双路径规划到 PEV 执行、财务证据核验与报告交付](docs/images/architecture-zh.svg)

DeepSeek 为适用的请求提出结构化计划。本地程序负责确认范围、取数、计算指标，并在交付前核验证据。

[详细架构](docs/product-architecture.md) · [指标定义](docs/financial-metrics.md) · [历史技术评测](docs/evaluation.md)

## 技术栈

Python 3.12、Streamlit、Altair、SEC EDGAR Submissions 与 Company Facts、LangGraph、openpyxl、uv。

## 能力边界与已知限制

- 内置归档覆盖微软、Alphabet 和苹果。Fastenal FY2025 使用实时 SEC 完成从发行人搜索到下载的验收。沃尔玛 FY2026 示例使用已采集的 SEC 响应回放。其他动态发行人的验证范围有限，实时 SEC 错误可能阻止交付。
- 最多分析三个完整财年的原始 USD、US GAAP 合并 10-K。后续重述或修订不会覆盖原始披露。相同 FY 标签可能对应不同起止日期和周数。
- 季度、分部、净销售额等独立收入项目、预测和币种转换超出范围。金融、保险、房地产及受监管公用事业需要专用口径。财年或申报标签冲突时，部分结果可能无法取得。自由现金流为经营现金流减现金购建 PP&E 的付款额，排除非现金租赁。
- 内部核验检查来源、期间、单位和计算一致性。独立财务验证将选定结果与原始申报对照。Windows 和 Ubuntu CI 覆盖离线运行。跨进程恢复仅覆盖 macOS/Linux 上的历史微软确定性 PEV CLI。

## 许可证

[MIT](LICENSE)。第三方材料沿用各自条款。
