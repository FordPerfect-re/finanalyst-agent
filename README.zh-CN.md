# FinAnalyst Agent 智能财务研究终端

[English](README.md) · **简体中文**

*以申报证据为基础的财务研究终端*

[![Python 3.12](https://img.shields.io/badge/Python-3.12-306998)](#快速开始) [![LangGraph](https://img.shields.io/badge/LangGraph-445166)](docs/architecture.md) [![192 tests passed](https://img.shields.io/badge/Tests-192%2F192-167B37)](docs/evaluation.md) [![MIT License](https://img.shields.io/badge/License-MIT-445166)](LICENSE)

---

## 开发动机

一项年度财务研究往往需要查找申报文件、确认各公司的财年区间、核对 XBRL 披露，再在表格里重建指标和图表。复核结论时，还得沿着这些步骤找回每个数字的依据。语言模型擅长理解问题，但生成的文字本身无法证明一个数字对应的申报、期间和计算口径。

## 项目概述

本机运行的 SEC 财务研究终端，可从 SEC 目录查找公司，开展年度财务分析与公司比较。输入自然语言问题，即可得到附有申报证据的研究结论、趋势图和可下载报告。

FinAnalyst Agent 面向从事历史财务比较的分析人员、研究者和学习者。系统将研究问题转为可执行的任务，并保留实际财务期间、指标口径和原始申报。研究终端和命令行使用同一套研究流程，便于复核与复现。

---

## 核心功能

- **自然语言规划。** 从请求中识别公司、财年、指标和交付要求。规则可覆盖的请求直接规划，复杂实时请求可调用受限的 DeepSeek 规划。
- **取数与财务计算。** 从 EDGAR Submissions 和 Company Facts 筛选年度披露，按已定义的口径计算利润率、自由现金流等指标。
- **同业比较。** 按公司保留实际财年起止日，并明确显示缺失数据、公司级覆盖和部分成功状态。
- **证据核验与报告。** 将事实和计算与结构化证据核对，保留申报链接、申报编号及 XBRL 标签，基于核验结果生成 HTML、Excel 和 JSON。
- **交互式研究终端。** 查看趋势、来源、覆盖、执行日志、模型请求与已报告的 Token 用量，在同一会话下载结果。

[财务指标口径](docs/financial-metrics.md) · [技术架构](docs/architecture.md)

---

## 设计理念

将语言模型用于需要语义理解的环节。受限规划器把复合问题映射到已支持的公司、财年和指标。执行前由本地逻辑校验业务范围以及用户要求的覆盖情况。

将需要可审计的工作交给确定性程序。取数和财务引擎筛选申报事实并计算指标。验证器核对财务结论与证据，覆盖检查明确缺少哪些财年、指标或交付物。报告保留这些状态和来源，方便读者复核数字及其适用条件。

---

## 产品演示

### 微软与 Alphabet · FY2024–FY2025

**研究任务** — 按各自披露的财年比较营收与自由现金流。

| FY2025 结果 | 财年截止日 | 营收（十亿美元） | 自由现金流（十亿美元） |
| --- | --- | ---: | ---: |
| 微软 | 2025-06-30 | 281.724 | 71.611 |
| Alphabet | 2025-12-31 | 402.836 | 73.266 |

![Streamlit 归档模式下的微软与 Alphabet 比较](outputs/p4-e004/screenshots/microsoft-alphabet-terminal-cropped.jpg)

### 微软 · FY2024–FY2026

**研究任务** — 查看微软三个财年的营收、营业利润率与自由现金流。FY2026 营收为 **331.839 十亿美元**，营业利润率为 **46.78%**，自由现金流为 **66.987 十亿美元**。

![Streamlit 归档模式下的微软财务概览](outputs/p4-e004/screenshots/microsoft-terminal-cropped.jpg)

| 研究范围 | 实际输出 |
| --- | --- |
| 微软与 Alphabet，FY2024–FY2025 | [HTML](examples/peer/research-report.html) · [Excel](examples/peer/financial-comparison.xlsx) · [JSON](examples/peer/report-data.json) |
| 微软，FY2024–FY2026 | [HTML](examples/microsoft/research-report.html) · [Excel](examples/microsoft/financial-comparison.xlsx) · [JSON](examples/microsoft/report-data.json) |
| 苹果，FY2025（2025 年 9 月 27 日截止） | [HTML](examples/apple/research-report.html) · [Excel](examples/apple/financial-comparison.xlsx) · [JSON](examples/apple/report-data.json) |

[归档数据与申报核对](outputs/p4-e002/README.md) · [独立实时 SEC 双公司验证](outputs/p4-e005-fix/sec-live/result.json)

---

## 系统架构

```mermaid
flowchart TD
    UI["Streamlit / 命令行"] --> R["run_research() · Assisted PEV"]
    R --> D{"规则能覆盖请求吗？"}
    D -->|能| G["计划范围与覆盖校验"]
    D -->|复杂实时请求| M["受限 DeepSeek 规划"]
    M --> G
    G -->|可执行| X["按公司隔离的 SEC 数据引擎"]
    G -->|待补充| U["请求澄清或标记未完成"]
    S["SEC 归档快照或实时 EDGAR"] --> X
    X --> F["确定性财务引擎"]
    F --> V["结论核验与交付覆盖检查"]
    V --> O["研究结论、图表、报告和执行记录"]
```

归档演示无需模型凭据。Baseline、LangGraph 和确定性 PEV 保留显式运行入口，供对照实验使用。[产品架构说明](docs/product-architecture.md)

## 实验评测

| Harness | 冻结 v1 离线回放 | v1 真实 DeepSeek、固定 SEC 数据 | v2 共同结果评分 |
| --- | ---: | ---: | ---: |
| Baseline | 24/24 | 5/7 | 10/16 |
| LangGraph | 24/24 | 6/7 | 13/16 |
| PEV | 24/24 | 7/7 | 6/16 |
| Assisted PEV | 24/24 | 7/7 | 15/16 |

v1 离线回放使用固定模型响应和 SEC 归档，每种 Harness 对 8 个用例重复 3 次。真实模型 v1 每种 Harness 执行 7 例，每例观察一次，财务工具使用固定 SEC 数据。v2 使用 8 个开发样本与 8 个复用留出样本，调用真实 DeepSeek，财务数据固定。按要求特定遥测的 v2 原评分，Assisted PEV 为 **15/16**，开发集 8/8、留出集 7/8，共 **9 次真实模型请求、5,334 个模型服务报告的 Token**。其他三种 Harness 按原评分均为 0/16，部分检查要求 Assisted PEV 遥测。表中的共同结果评分使用另一套口径。这些是定向工程实验，复用留出样本用于修复回归。

发布前修复的全量自动化测试为 **192/192**。跨进程恢复在微软确定性 PEV 路径的故障注入测试中通过 **10/10**。微软与 Alphabet 的独立实时验证直连了四个 SEC 端点，两家公司均通过核验。[评测口径与复现方法](docs/evaluation.md) · [历史评分与失败证据](outputs/p3-e006/README.md) · [发布验证](outputs/p4-e005-fix/README.md)

## 快速开始

安装 uv 后，在项目根目录执行以下命令。Python 3.12 环境和依赖由锁文件管理。

发布候选在 macOS 本地验收。GitHub Actions 在 Windows 和 Ubuntu 运行完整离线应用测试、评测框架测试和三个归档 CLI 演示。PEV 检查点（`--checkpoint-dir`、`--resume-task`、`--checkpoint-status` 和 `--pause-after`）仅适用于 macOS/Linux 的微软确定性 CLI。使用 Windows PowerShell 时，将下方每条 CLI 命令写成一行，并省去 Bash 的续行反斜杠。

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

打开本机终端，选择「微软与 Alphabet」并点击「执行研究」。默认的「归档数据演示」使用仓库中的 SEC 快照，无需凭据。当前界面为中文。[安装 uv](https://docs.astral.sh/uv/getting-started/installation/) · [打开本机终端](http://127.0.0.1:8514)

```bash
uv run --locked --offline python -m finanalyst_agent \
  --llm-agent-prompt "比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。" \
  --archived --report-format html --report-format excel --report-dir outputs/demo-cn
```

在终端选择「实时 SEC 研究」，在弹窗填写 EDGAR 联系姓名和邮箱。支持自动填充的浏览器可提供已保存的信息。终端在当前会话使用这组信息，向 SEC 请求数据时会随请求发送。CLI 实时研究通过 `.env` 的 `SEC_USER_AGENT` 或 `--sec-user-agent` 配置 ASCII 姓名或机构和有效邮箱。确定性任务可在没有模型配置和 Key 时运行。辅助规划使用 `LLM_PROVIDER=deepseek` 与 `DEEPSEEK_API_KEY`。下方命令会加载已有或新建的 `.env`。

```bash
test -f .env || cp .env.example .env
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

使用命令行时，将 `--env-file .env` 传给 uv，并移除 `--archived`。触发辅助规划时，DeepSeek 会收到研究问题和规划约束。[环境变量模板](.env.example) · [UAT 用例与预期结果](docs/uat.md) · [SEC 访问要求](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

## 能力边界（Known Limitations）

- 归档覆盖微软、Alphabet 和苹果，报告标明数据来自固定快照。实时模式读 SEC，取数失败时显示原因。侧栏可确认公司，自由输入建议用明确的 ticker 或 CIK。确认的 CIK 可直接查询 submissions，名称歧义时需选择或确认主体。
- 最多取得三个完整的 USD／US GAAP 原始 10-K 合并财年。保留原始申报和 accession，后续重述与修订不会替换历史值。相同 FY 标签的实际起止和周数可能不同。标签语义或财年元数据冲突时，相关公司可能不可用。
- 支持合并营业收入、净利润、增长、利润率、现金流及指标说明中列出的比率。独立净销售额、分部、币种转换、季度及预测超出范围。银行、保险、REIT、公用事业需额外口径。FCF 为经营现金流减现金购买 PP&E；现金 CapEx 不含非现金租赁，也不扣资产出售收入。
- 本候选版独立对账覆盖 MSFT、Alphabet、AAPL、FAST 的 35 个选定结果。Fastenal FY2025 通过了浏览器实时 SEC 目录搜索、发行人选择、取数和 HTML、Excel、JSON 下载。其他动态发行人的验收仅覆盖选定的采集数据回放或受控案例。内部一致性核验检查身份、期间、单位、来源和复算；独立财务验证逐项对照原始 10-K。
- Windows/Linux 证据对应公开版离线 CI。本候选版在 macOS 验证。SQLite 恢复适用于历史微软确定性 PEV CLI，默认 Assisted PEV 和 Streamlit 会话没有跨进程恢复。

[三个归档演示与复现](docs/demos.md) · [指标定义](docs/financial-metrics.md) · [架构说明](docs/architecture.md)

## 功能冻结

v0.13.0 起冻结常规功能开发。后续仅考虑重大财务准确性、安全、安装或运行问题的必要修复。

项目原创代码与文档采用 MIT 许可。第三方材料沿用各自条款。[许可证](LICENSE) · [发布记录与数据来源](docs/release.md)
