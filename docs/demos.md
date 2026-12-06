# Research reports / 研究报告

[Static report gallery / 静态报告展示](https://fordperfect-re.github.io/finanalyst-agent/)

The gallery serves generated HTML reports for offline viewing of previously collected data. It does not run a live research Agent. The three built-in demos use SEC archives. The Walmart case replays captured SEC responses.

展示页提供已经生成的 HTML 报告，不提供在线实时 Agent 服务。前三个内置示例使用归档，沃尔玛案例使用已采集的 SEC 响应回放。

## Peer report

### Microsoft and Alphabet FY2024–FY2025 · 微软与 Alphabet 财务比较

**Data source / 数据来源** · Archived original SEC 10-K filings / SEC 原始 10-K 归档

**Scope / 口径** · Consolidated US GAAP, USD billions for amounts / US GAAP 合并口径，金额单位为十亿美元

| Company / 公司 | FY | Actual reporting period / 实际期间 | Revenue / 营业收入 | Net income / 净利润 | Operating margin / 营业利润率 | Operating cash flow / 经营现金流 | Free cash flow / 自由现金流 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Microsoft | FY2024 | 2023-07-01 to 2024-06-30 | 245.122 | 88.136 | 44.64% | 118.548 | 74.071 |
| Microsoft | FY2025 | 2024-07-01 to 2025-06-30 | 281.724 | 101.832 | 45.62% | 136.162 | 71.611 |
| Alphabet | FY2024 | 2024-01-01 to 2024-12-31 | 350.018 | 100.118 | 32.11% | 125.299 | 72.764 |
| Alphabet | FY2025 | 2025-01-01 to 2025-12-31 | 402.836 | 132.170 | 32.03% | 164.713 | 73.266 |

Free cash flow is operating cash flow less cash paid to acquire property, plant and equipment. The FY2025 cash payments were USD 64.551 billion for Microsoft and USD 91.447 billion for Alphabet. The comparison aligns reported year labels and preserves the original periods.

自由现金流为经营现金流减现金购建不动产、厂房和设备的付款额。FY2025 微软和 Alphabet 的该项付款额分别为 645.51 亿和 914.47 亿美元。比较按披露的财年标签排列，保留各公司的实际日期。

[Microsoft FY2024](https://www.sec.gov/Archives/edgar/data/789019/000095017024087843/msft-20240630.htm) · [Microsoft FY2025](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm) · [Alphabet FY2024](https://www.sec.gov/Archives/edgar/data/1652044/000165204425000014/goog-20241231.htm) · [Alphabet FY2025](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm)

## Reproduce

All examples use checked-in SEC snapshots. Python 3.12 and the locked dependencies are required. SEC and model credentials are optional for these examples. Each command exports HTML, Excel and JSON and records the actual fiscal periods.

三个示例使用随仓库提供的 SEC 归档。安装锁定依赖后，无需 SEC 联系信息或模型 Key 即可复现。三种报告都保留原始申报链接及实际财务期间。

```sh
uv sync --locked
uv run --locked --offline streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

In the local terminal, expand **归档研究示例**, load the corresponding example and choose **执行研究** with the example question unchanged. For CLI use, replace `QUERY` with the chosen question.

在本机终端展开「归档研究示例」，载入对应示例并保留原问题，再点击「执行研究」。命令行运行时，将 `QUERY` 替换为对应问题。PowerShell 也可执行下面的单行命令。

```sh
uv run --locked --offline python -X utf8 -m finanalyst_agent --llm-agent-prompt "QUERY" --archived --report-format html --report-format excel --report-dir outputs/demo
```

| Case | CLI or UI question | Sample reports |
| --- | --- | --- |
| Microsoft FY2024–FY2026 cash-flow trend / 微软三年现金流 | 微软 FY2024–FY2026 的营收、营业利润率和自由现金流。 | [Open HTML](https://fordperfect-re.github.io/finanalyst-agent/reports/microsoft.html) · [Excel](../examples/microsoft/financial-comparison.xlsx) · [JSON](../examples/microsoft/report-data.json) |
| Microsoft and Alphabet FY2024–FY2025 / 双公司比较 | Compare MSFT and Alphabet FY2024–FY2025 revenue and free cash flow. | [Open HTML](https://fordperfect-re.github.io/finanalyst-agent/reports/peer.html) · [Excel](../examples/peer/financial-comparison.xlsx) · [JSON](../examples/peer/report-data.json) |
| Apple FY2025 / 苹果 FY2025 实际期末 | Apple FY2025 revenue, operating cash flow and free cash flow. | [Open HTML](https://fordperfect-re.github.io/finanalyst-agent/reports/apple.html) · [Excel](../examples/apple/financial-comparison.xlsx) · [JSON](../examples/apple/report-data.json) |

- Microsoft FY2024–FY2026 free cash flow was 74,071, 71,611 and 66,987 million USD. Operating cash flow rose over the window, while cash purchases of PP&E rose by more. [Microsoft FY2026 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm)
- In FY2025, Microsoft and Alphabet reported periods ending June 30 and December 31 respectively. Their free cash flow was 71,611 and 73,266 million USD using operating cash flow less cash purchases of PP&E. [Microsoft FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm) · [Alphabet FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm)
- Apple FY2025 covered the 52 weeks ending September 27, 2025. Revenue was 416,161, operating cash flow 111,482, and free cash flow 98,767 million USD. [Apple FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm)

The release audit compared 35 selected amounts and computed results for Microsoft, Alphabet, Apple and Fastenal with original filings or independent calculations. This evidence applies to the selected fields and periods. The live browser check used SEC directory search for `FAST`, selected Fastenal and ran `FY2025 revenue, operating cash flow and free cash flow.` All three formats downloaded. The reporting period was January 1 to December 31, 2025. Revenue (the filing's consolidated net sales line), operating cash flow and cash purchases of PP&E were 8,200.5, 1,295.9 and 245.3 million USD. Free cash flow was independently recomputed as 1,050.6 million USD. This live acceptance covers the Fastenal case. [Fastenal FY2025 Form 10-K](https://www.sec.gov/Archives/edgar/data/815556/000081555626000009/fast-20251231.htm)

本次发布验收对照原始申报与独立计算，核对了微软、Alphabet、苹果与 Fastenal 的 35 个选定结果。结论限于所查字段及期间。实时验收在浏览器搜索 `FAST`、选择 Fastenal、提交上述 FY2025 请求，并下载三种格式。实际期间是 2025 年 1 月 1 日至 12 月 31 日，按原始申报核对了合并营收、经营现金流、现金资本支出，并独立复算了自由现金流。实时验收范围限于该案例。 [Fastenal FY2025 原始 10-K](https://www.sec.gov/Archives/edgar/data/815556/000081555626000009/fast-20251231.htm)


## Walmart FY2026 replay / 沃尔玛 FY2026 回放

The live-data path was tested locally with captured SEC Submissions and Company Facts. The published report covers the period from February 1, 2025 to January 31, 2026. The original 10-K reports USD 713.163 billion in total revenue, made up of USD 706.413 billion in net sales and USD 6.750 billion in membership and other income. The reported operating income gives a 4.18% operating margin on total revenue. Gross margin remains unavailable in the report because the filing's gross profit uses a sales basis.

在本地以采集的 SEC Submissions 和 Company Facts 回放实时取数路径。报告覆盖 2025 年 2 月 1 日至 2026 年 1 月 31 日。原始 10-K 的合并总收入为 7,131.63 亿美元，由净销售额 7,064.13 亿美元与会员及其他收入 67.50 亿美元构成。按总收入复算营业利润率为 4.18%。毛利基于销售额口径，因此报告留空毛利率。

[Open the replayed HTML report / 查看回放报告](https://fordperfect-re.github.io/finanalyst-agent/reports/walmart.html) · [Original SEC 10-K / 原始申报](https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm)
