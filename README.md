# FinAnalyst Agent

**English** · [简体中文](README.zh-CN.md)

A financial research terminal for comparing annual results and tracing them to original SEC EDGAR filings.

[![Offline CI](https://github.com/FordPerfect-re/finanalyst-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/FordPerfect-re/finanalyst-agent/actions/workflows/ci.yml) · [Release v0.14.0](https://github.com/FordPerfect-re/finanalyst-agent/releases/tag/v0.14.0) · [MIT license](LICENSE)

## Preview

### Home

![FinAnalyst home with the research question, settings and archived examples](docs/images/research-home.jpg)

### Research example

![FinAnalyst comparing Microsoft and Alphabet, with FY2025 figures, revenue trends and free cash flow](docs/images/research-workbench.jpg)

## View a research report

Open the [static report gallery](https://fordperfect-re.github.io/finanalyst-agent/) or read the [Microsoft and Alphabet FY2024–FY2025 HTML report](https://fordperfect-re.github.io/finanalyst-agent/reports/peer.html). The gallery displays generated reports. [Reproduction steps and downloads](docs/demos.md)

## Core capabilities

- **Research scope.** State a question in natural language and confirm the issuer, reporting years and metrics. Covered requests use rules. More complex live requests can use bounded model planning.
- **Filing evidence.** Review each issuer's actual period, original Form 10-K, accession numbers and XBRL tags.
- **Financial analysis.** Calculate margins and cash flow using documented formulas, compare issuers by reported fiscal year, and keep missing values visible.
- **Research delivery.** Export HTML, Excel and JSON from the same structured results, with coverage and filing sources included.

## Research examples

| Archived case | What the results show |
| --- | --- |
| Microsoft FY2024–FY2026 | Operating cash flow rose from USD 118.548 billion to USD 182.935 billion while free cash flow fell from USD 74.071 billion to USD 66.987 billion. |
| Microsoft and Alphabet FY2024–FY2025 | The FY2025 labels refer to different periods. Microsoft closed on June 30 and Alphabet on December 31. Their free cash flow was USD 71.611 billion and USD 73.266 billion, respectively. |
| Apple FY2025 | Apple reported revenue of USD 416.161 billion for the 52 weeks ended September 27, 2025. |

See the [reproduction steps and original filings](docs/demos.md).

## Quick start

Install uv, then run the following commands in the repository root. The lockfile uses Python 3.12.

```sh
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

Open the [local terminal](http://127.0.0.1:8514). To try it offline, expand **归档研究示例**, select **微软与 Alphabet**, then choose **执行研究**. An example loaded from this section uses archived data while its question stays unchanged.

The terminal defaults to live SEC research. Include each issuer's name, ticker or CIK in the question. When prompted, supply a name or organization in ASCII and a valid contact email. The terminal sends this contact to SEC with EDGAR requests. CLI users can set `SEC_USER_AGENT` in `.env` using the [environment template](.env.example). Assisted planning additionally uses `LLM_PROVIDER=deepseek` and `DEEPSEEK_API_KEY`. Deterministic requests can run without model credentials.

## Architecture

![Five layers of FinAnalyst architecture, from issuer confirmation and dual-path planning to PEV execution, financial evidence checks and report delivery](docs/images/architecture-en.svg)

DeepSeek proposes a structured plan for eligible requests. Local code confirms the financial scope, retrieves data, calculates metrics and checks evidence before delivery.

[Architecture guide](docs/architecture.md) · [Metric definitions](docs/financial-metrics.md) · [Historical evaluation](docs/evaluation.md)

## Technology

Python 3.12, Streamlit, Altair, SEC EDGAR Submissions and Company Facts, LangGraph, openpyxl and uv.

## Known limitations

- Built-in archives cover Microsoft, Alphabet and Apple. Fastenal FY2025 was verified from issuer search through download using live SEC access. The Walmart FY2026 example replays captured SEC responses. Validation for other dynamic issuers is limited, and live SEC errors can block delivery.
- Analysis covers up to three complete fiscal years of original, consolidated, USD US GAAP Form 10-K data. Later restatements and amendments do not replace original values. Fiscal-year labels and actual dates or week counts can differ across issuers.
- Quarterly data, segments, standalone revenue components such as net sales, forecasts and currency conversion are outside scope. Financial, insurance, real estate and regulated utility issuers need dedicated accounting policies. Conflicting filing labels or fiscal-year metadata can leave data unavailable. Free cash flow is operating cash flow less cash paid to acquire PP&E, excluding noncash leases.
- Internal checks assess provenance, periods, units and calculation consistency. Independent verification compares selected results with original filings. Windows and Ubuntu CI covers offline flows. Cross-process recovery is limited to the legacy deterministic Microsoft PEV CLI on macOS and Linux.

## License

[MIT](LICENSE). Third-party materials retain their own terms.
