# FinAnalyst Agent 智能财务研究终端

[English](README.md) · [系统架构](docs/architecture.md) · [财务指标口径](docs/financial-metrics.md) · [评测与复现](docs/evaluation.md)

FinAnalyst Agent 是本机运行的 SEC 财务研究工具，支持微软（MSFT）、Alphabet（GOOG／GOOGL）和苹果（AAPL）。提出自然语言问题后，系统按计划取数，核验财务数据、计算与来源，生成研究结论，并交付 HTML、Excel 和 JSON。

![Streamlit 归档模式运行微软与 Alphabet 双公司趋势的真实截图](outputs/p4-e004/screenshots/microsoft-alphabet-trends.jpg)

## 安装并启动

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，在项目目录执行以下命令。锁文件维护 Python 3.12 环境及依赖版本。

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

打开[研究终端](http://127.0.0.1:8514)，在侧栏选择「微软与 Alphabet」，点击「执行研究」。默认的「归档数据演示」使用仓库中的 SEC 快照，无需密钥。也可以设置公司、起止财年和分析主题，或直接把研究范围写进问题。界面显示数据模式、验证结果和执行记录。

### 在命令行生成报告

```bash
uv run --locked python -m finanalyst_agent \
  --llm-agent-prompt "比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。" \
  --archived --report-format html --report-format excel --report-dir outputs/demo-cn
```

命令输出报告与执行记录路径。HTML 可独立打开，Excel 保留数值单元格和原生图表，JSON 保存报告数据的原始精度。

## 研究案例

| 研究范围 | 样例 |
| --- | --- |
| 微软 FY2024–FY2026 | [HTML](outputs/p4-e003/examples/microsoft/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft/report/report-data.json) |
| 微软与 Alphabet FY2024–FY2025 | [HTML](outputs/p4-e003/examples/microsoft-alphabet/report/research-report.html) · [Excel](outputs/p4-e004/microsoft-alphabet.xlsx) · [JSON](outputs/p4-e004/microsoft-alphabet.json) · [浏览器执行记录](outputs/p4-e004/microsoft-alphabet-trace.json) |

归档对比显示，微软截至 2025 年 6 月 30 日的 FY2025 营收为 **2,817.24 亿美元**，Alphabet 截至 2025 年 12 月 31 日的 FY2025 营收为 **4,028.36 亿美元**。报告保留两家公司的实际期间，并附原始 10-K 和 XBRL 来源。[归档数据与核对依据](outputs/p4-e002/README.md)

## 功能与架构

```mermaid
flowchart LR
    A["Streamlit / CLI"] --> B["统一研究入口"]
    B --> C["规则计划 / 受限 DeepSeek 计划"]
    C --> D["按公司取数与财务计算"]
    D --> E["数据核验与任务覆盖检查"]
    E --> F["结论、图表和报告"]
```

- 规则能覆盖的查询直接执行。复杂实时任务先由 DeepSeek 提出结构化计划，再校验公司、财年、指标和交付要求。
- 财务引擎以完整财年、原始申报及 USD 为基础。缺失数据保留为空并附原因，部分成功可继续下载已核验结果。
- Streamlit 支持趋势图、来源查看、模型请求与 Token 记录。重复提交同一任务时复用会话结果。

## 实时 SEC 研究

将[环境变量模板](.env.example)复制为 `.env`，填写用于 EDGAR 的姓名及联系邮箱 `SEC_USER_AGENT`。需要模型辅助规划时再配置 `DEEPSEEK_API_KEY`。联系信息用于 SEC 请求，模型收到研究问题及规划约束。[SEC 公平访问要求](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

```bash
cp .env.example .env
# 本地填写 .env 后启动。
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

在侧栏切换到「实时 SEC 研究」。命令行使用同样的环境配置并去掉 `--archived`。实时结果以运行当时的申报与网络状态为准。[真实联调及失败证据](outputs/p4-e005/README.md)

## 测试与复现

```bash
uv run --locked --offline python -m unittest discover -s tests -v
uv run --locked --offline python -m unittest discover -s benchmark/tests -v
```

[评测报告](docs/evaluation.md)提供离线回放、真实模型调用、实时 SEC 及其各自的样本和口径，保留历史评分规则和失败记录。

## 能力边界

每家公司一次最多覆盖最近三个已申报的完整财年。Apple 支持 52／53 周会计年度。同比与同业比较使用各公司报告期间与 USD 金额。用途为历史财务研究，SQLite 恢复覆盖确定性 MSFT PEV 路径。[详细架构与边界](docs/architecture.md)

项目许可证和 GitHub 公开发布均待所有者确认。[发布记录与第三方来源](docs/release.md)
