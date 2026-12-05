# Archived research demos / 归档研究演示

All examples use checked-in SEC snapshots. Python 3.12 and the locked dependencies are required. SEC and model credentials are optional for these examples. Each command exports HTML, Excel and JSON and records the actual fiscal periods.

三个示例使用随仓库提供的 SEC 归档。安装锁定依赖后，无需 SEC 联系信息或模型 Key 即可复现。三种报告都保留原始申报链接及实际财务期间。

```sh
uv sync --locked
uv run --locked --offline streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

In the local terminal, stay in **归档数据演示**, paste a question from the table and choose **执行研究**. For CLI use, replace `QUERY` with the chosen question.

在本机终端选择「归档数据演示」，粘贴表中的问题并点击「执行研究」。命令行运行时，将 `QUERY` 替换为对应问题。PowerShell 也可执行下面的单行命令。

```sh
uv run --locked --offline python -X utf8 -m finanalyst_agent --llm-agent-prompt "QUERY" --archived --report-format html --report-format excel --report-dir outputs/demo
```

| Case | CLI or UI question | Sample reports |
| --- | --- | --- |
| Microsoft FY2024–FY2026 cash-flow trend / 微软三年现金流 | 微软 FY2024–FY2026 的营收、营业利润率和自由现金流。 | [HTML](../examples/microsoft/research-report.html) · [Excel](../examples/microsoft/financial-comparison.xlsx) · [JSON](../examples/microsoft/report-data.json) |
| Microsoft and Alphabet FY2024–FY2025 / 双公司比较 | Compare MSFT and Alphabet FY2024–FY2025 revenue and free cash flow. | [HTML](../examples/peer/research-report.html) · [Excel](../examples/peer/financial-comparison.xlsx) · [JSON](../examples/peer/report-data.json) |
| Apple FY2025 / 苹果 FY2025 实际期末 | Apple FY2025 revenue, operating cash flow and free cash flow. | [HTML](../examples/apple/research-report.html) · [Excel](../examples/apple/financial-comparison.xlsx) · [JSON](../examples/apple/report-data.json) |

- Microsoft FY2024–FY2026 free cash flow was 74,071, 71,611 and 66,987 million USD. Operating cash flow rose over the window, while cash purchases of PP&E rose by more. [Microsoft FY2026 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm)
- In FY2025, Microsoft and Alphabet reported periods ending June 30 and December 31 respectively. Their free cash flow was 71,611 and 73,266 million USD using operating cash flow less cash purchases of PP&E. [Microsoft FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm) · [Alphabet FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm)
- Apple FY2025 covered the 52 weeks ending September 27, 2025. Revenue was 416,161, operating cash flow 111,482, and free cash flow 98,767 million USD. [Apple FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm)

The release audit compared 35 selected amounts and computed results for Microsoft, Alphabet, Apple and Fastenal with original filings or independent calculations. This evidence applies to the selected fields and periods. The live browser check used SEC directory search for `FAST`, selected Fastenal and ran `FY2025 revenue, operating cash flow and free cash flow.` All three formats downloaded. The reporting period was January 1 to December 31, 2025. Revenue (the filing's consolidated net sales line), operating cash flow and cash purchases of PP&E were 8,200.5, 1,295.9 and 245.3 million USD. Free cash flow was independently recomputed as 1,050.6 million USD. This live acceptance covers the Fastenal case. [Fastenal FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/815556/000081555626000009/fast-20251231.htm)

本次发布验收对照原始申报与独立计算，核对了微软、Alphabet、苹果与 Fastenal 的 35 个选定结果。结论限于所查字段及期间。实时验收在浏览器搜索 `FAST`、选择 Fastenal、提交上述 FY2025 请求，并下载三种格式。实际期间是 2025 年 1 月 1 日至 12 月 31 日，按原始申报核对了合并营收、经营现金流、现金资本支出，并独立复算了自由现金流。实时验收范围限于该案例。 [Fastenal FY2025 原始 10-K](https://www.sec.gov/Archives/edgar/data/815556/000081555626000009/fast-20251231.htm)
