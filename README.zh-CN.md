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
| 微软与 Alphabet，FY2024–FY2025 | [HTML](outputs/p4-e003/examples/microsoft-alphabet/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft-alphabet/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft-alphabet/report/report-data.json) · [界面运行记录](outputs/p4-e004/microsoft-alphabet-trace.json) |
| 微软，FY2024–FY2026 | [HTML](outputs/p4-e003/examples/microsoft/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft/report/report-data.json) |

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

Windows、macOS 和 Linux 均可运行归档演示。PEV 检查点（`--checkpoint-dir`、`--resume-task`、`--checkpoint-status` 和 `--pause-after`）需要 macOS 或 Linux。使用 Windows PowerShell 时，将下方每条 CLI 命令写成一行，并省去 Bash 的续行反斜杠。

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

实时研究需按模板建立 `.env`，在 `SEC_USER_AGENT` 填写 EDGAR 联系姓名与邮箱。复杂问题需要模型辅助规划时，再填写 `DEEPSEEK_API_KEY`。已配置的 `.env` 可直接沿用。

```bash
test -f .env || cp .env.example .env
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

在界面选择「实时 SEC 研究」。使用命令行时，将 `--env-file .env` 传给 uv，并移除 `--archived`。SEC 会收到 EDGAR 联系信息。触发辅助规划时，DeepSeek 会收到研究问题和规划约束。[环境变量模板](.env.example) · [UAT 用例与预期结果](docs/uat.md) · [SEC 访问要求](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

## 能力边界

在「实时 SEC 研究」中可按公司名称、Ticker 或 CIK 搜索并添加公司。CLI 可在引号内用 `$NVDA`、`$WMT` 等明确指定发行人。实时模式取最多三个完整财年的美元 US GAAP 合并事实，保留各公司的原始 FY 标签和实际期间。缺少可比标签的指标留空。金融、保险、房地产、公用事业及 SIC 未知的发行人需专用口径。归档演示覆盖微软、Alphabet 和苹果。SQLite 恢复覆盖微软确定性 PEV 路径。本项目的用途为历史财务研究。[实测发行人和失败证据](outputs/p4-ext-001/README.md) · [详细架构](docs/architecture.md)

## 未来规划

后续拟探索带证据及覆盖检查的多步深度研究、假设明确且可复核的估值分析，以及在完成申报和财年口径核对后支持更多上市公司。

项目原创代码与文档采用 MIT 许可。第三方材料沿用各自条款。[许可证](LICENSE) · [发布记录与数据来源](docs/release.md)
