# FinAnalyst Agent

[简体中文](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Financial metrics](docs/financial-metrics.md) · [Evaluation](docs/evaluation.md)

FinAnalyst Agent is a local research terminal for comparing annual financial statements from SEC filings. It follows a natural-language question through a bounded research plan, checks facts and calculations against filing evidence, and produces a research note with downloadable HTML, Excel, and JSON. The current issuers are Microsoft (MSFT), Alphabet (GOOG/GOOGL), and Apple (AAPL).

![Streamlit terminal showing Microsoft and Alphabet's fiscal-year trend charts in archived mode](outputs/p4-e004/screenshots/microsoft-alphabet-trends.jpg)

## Start locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run these commands from the project directory. The lockfile resolves the Python 3.12 environment and its dependencies.

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

Open [the research terminal](http://127.0.0.1:8514), choose the **微软与 Alphabet** example, and click **执行研究**. The default **归档数据演示** mode uses the checked-in SEC snapshots and needs no credentials. Use the sidebar to set companies, fiscal years, and topics, or write the scope directly in the question. The interface labels each completed task with its data mode and exposes the execution record.

### Generate reports from the command line

```bash
uv run --locked python -m finanalyst_agent \
  --llm-agent-prompt "Compare MSFT and Alphabet FY2024–FY2025 revenue and free cash flow." \
  --archived --report-format html --report-format excel --report-dir outputs/demo
```

The command prints a run summary with paths to the self-contained HTML report, the Excel workbook, the exact-data JSON and the execution trace. Repeated runs save separate files.

## Research examples

| Scope | Example outputs |
| --- | --- |
| Microsoft FY2024–FY2026 | [HTML](outputs/p4-e003/examples/microsoft/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft/report/report-data.json) |
| Microsoft and Alphabet FY2024–FY2025 | [HTML](outputs/p4-e003/examples/microsoft-alphabet/report/research-report.html) · [Excel](outputs/p4-e004/microsoft-alphabet.xlsx) · [JSON](outputs/p4-e004/microsoft-alphabet.json) · [Browser execution trace](outputs/p4-e004/microsoft-alphabet-trace.json) |

In the archived FY2025 comparison, Microsoft reported **$281.724 billion** in revenue for the year ended June 30, 2025, and Alphabet reported **$402.836 billion** for the year ended December 31, 2025. The workbook keeps these periods separate and links values to the original 10-K filings. [Source snapshots and cross-checks](outputs/p4-e002/README.md)

## How it works

```mermaid
flowchart LR
    A["Streamlit or CLI"] --> B["run_research()"]
    B --> C["Rules or bounded DeepSeek planner"]
    C --> D["Issuer-scoped SEC data and financial engine"]
    D --> E["Verifier and request coverage"]
    E --> F["Research note, charts and reports"]
```

- **Evidence-backed calculations.** Validate form, issuer, XBRL context, currency and actual full-year periods before calculating financial metrics. Reconcile figures and annotate unavailable inputs.
- **Bounded planning.** Use deterministic rules for covered questions. For more complex live queries, DeepSeek proposes a structured plan that must pass local scope, metric and coverage checks before execution.
- **Auditable outputs.** Reports share the same verified data. JSON preserves whole-dollar amounts and full Decimal ratio strings. Excel contains native charts and numeric cells. Download the execution trace to review validation, tool calls, model requests and reported tokens.
- **Company-level coverage.** When a year or issuer is unavailable, retain verified results and flag incomplete scope. Compare reporting fiscal years using their actual dates.

## Live SEC research

Copy the [configuration template](.env.example) to `.env` and set `SEC_USER_AGENT` to your name and EDGAR contact email. Set `DEEPSEEK_API_KEY` for queries that need assisted planning. The SEC contact is sent to SEC for data access. The planner receives the research prompt and plan constraints. [SEC fair-access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

```bash
cp .env.example .env
# Edit .env locally before starting a live session.
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

Select **实时 SEC 研究** in the terminal. To run the same CLI question against SEC, use the environment file and omit `--archived`. Live runs depend on the filings and service availability at execution time. An incomplete run can still have downloadable, verified results. [Integration evidence and known failures](outputs/p4-e005/README.md)

## Test and reproduce

```bash
uv run --locked --offline python -m unittest discover -s tests -v
uv run --locked --offline python -m unittest discover -s benchmark/tests -v
```

[Evaluation results and replay commands](docs/evaluation.md) distinguish recorded SEC fixtures, actual model usage, and direct SEC runs. Historical harnesses and scorecards remain available for comparison.

## Scope

The research window is the latest three filed full fiscal years per issuer. Apple can have a 52- or 53-week year. Peer comparisons use reported fiscal periods and USD. The terminal covers historical financial analysis, with SQLite recovery limited to the deterministic MSFT PEV entry point. Coverage gaps, filing revisions, model planning errors and SEC connection failures can affect results. [Architecture](docs/architecture.md)

Project license and GitHub publication are pending owner approval. The [release record](docs/release.md) lists third-party sources and the publication status.
