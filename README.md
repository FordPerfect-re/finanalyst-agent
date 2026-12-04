# FinAnalyst Agent

**English** · [简体中文](README.zh-CN.md)

*An evidence-driven financial research terminal*

[![Python 3.12](https://img.shields.io/badge/Python-3.12-306998)](#quick-start) [![LangGraph](https://img.shields.io/badge/LangGraph-445166)](docs/architecture.md) [![192 tests passed](https://img.shields.io/badge/Tests-192%2F192-167B37)](docs/evaluation.md) [![MIT License](https://img.shields.io/badge/License-MIT-445166)](LICENSE)

---

## Motivation

Annual financial research often starts by finding the right filings, aligning company fiscal years, reconciling XBRL disclosures, and rebuilding calculations and charts in a spreadsheet. Reviewing the work means tracing each number back through those steps. An LLM can help interpret the question, but its generated prose alone cannot establish the filing, period or calculation behind a financial figure.

## Overview

A local financial research terminal for studying annual SEC filings and comparing companies discovered through the SEC directory. Ask a question in natural language and get a research note, charts and downloadable reports with filing-level evidence.

FinAnalyst Agent is for analysts, researchers and students who want reproducible historical financial comparisons. It turns a research question into a bounded workflow and keeps the underlying periods, metric definitions and original filings visible. The same workflow runs in a local Streamlit terminal and from the command line.

---

## Core Capabilities

- **Research planning.** Resolve companies, fiscal years, metrics and requested outputs from natural language. Covered questions use rules. Complex live requests can use bounded DeepSeek planning.
- **SEC data and metrics.** Read EDGAR Submissions and Company Facts, select annual disclosures and compute metrics such as margins and free cash flow using documented definitions.
- **Peer comparison.** Keep each issuer’s actual reporting dates, and surface missing data, company-level coverage and partial results.
- **Verification and reporting.** Check claims against structured evidence and keep filing links, accession numbers and XBRL tags available. Generate HTML, Excel and JSON from verified data.
- **Interactive terminal.** Inspect trends, filings, coverage, execution logs, model requests and reported token usage. Download results from the same session.

[Financial metric definitions](docs/financial-metrics.md) · [Technical architecture](docs/architecture.md)

---

## Design Philosophy

Use language models where they add flexibility. A bounded planner can map a compound question to the available issuers, periods and metrics. Local validation checks that plan against product scope and requested coverage before execution.

Use deterministic code where auditability matters. The data and financial engines select filing facts and calculate metrics. The verifier checks evidence and claims, and the coverage check identifies missing years, metrics or deliverables. Reports carry the resulting status and evidence forward so readers can review both the figures and their limits.

---

## Demo

### Microsoft and Alphabet · FY2024–FY2025

**Research task** — Compare revenue and free cash flow across both companies’ reported fiscal years.

| FY2025 result | Fiscal year ended | Revenue (USD bn) | Free cash flow (USD bn) |
| --- | --- | ---: | ---: |
| Microsoft | June 30, 2025 | 281.724 | 71.611 |
| Alphabet | December 31, 2025 | 402.836 | 73.266 |

![Archived Microsoft and Alphabet comparison in the Streamlit terminal](outputs/p4-e004/screenshots/microsoft-alphabet-terminal-cropped.jpg)

### Microsoft · FY2024–FY2026

**Research task** — Review Microsoft’s revenue, operating margin and free cash flow over three fiscal years. In FY2026, revenue was **$331.839 billion**, operating margin was **46.78%**, and free cash flow was **$66.987 billion**.

![Archived Microsoft overview in the Streamlit terminal](outputs/p4-e004/screenshots/microsoft-terminal-cropped.jpg)

| Research scope | Actual outputs |
| --- | --- |
| Microsoft and Alphabet, FY2024–FY2025 | [HTML](outputs/p4-e003/examples/microsoft-alphabet/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft-alphabet/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft-alphabet/report/report-data.json) · [UI run trace](outputs/p4-e004/microsoft-alphabet-trace.json) |
| Microsoft, FY2024–FY2026 | [HTML](outputs/p4-e003/examples/microsoft/report/research-report.html) · [Excel](outputs/p4-e003/examples/microsoft/report/financial-comparison.xlsx) · [JSON](outputs/p4-e003/examples/microsoft/report/report-data.json) |

[Archived data and filing cross-checks](outputs/p4-e002/README.md) · [Separate live SEC peer run](outputs/p4-e005-fix/sec-live/result.json)

---

## System Architecture

```mermaid
flowchart TD
    UI["Streamlit / CLI"] --> R["run_research() · Assisted PEV"]
    R --> D{"Can rules cover the request?"}
    D -->|Yes| G["Plan scope and coverage checks"]
    D -->|Complex live request| M["Bounded DeepSeek planner"]
    M --> G
    G -->|Executable| X["Issuer-scoped SEC data engine"]
    G -->|Unresolved| U["Clarification or incomplete result"]
    S["Archived SEC snapshots or live EDGAR"] --> X
    X --> F["Deterministic financial engine"]
    F --> V["Claim verification and delivered coverage"]
    V --> O["Research note, charts, reports and trace"]
```

Archived demos run without model credentials. The baseline, LangGraph and deterministic PEV harnesses remain available for explicit experiments. [Product architecture](docs/product-architecture.md)

## Evaluation

| Harness | Frozen v1 offline replay | v1 with live DeepSeek and fixed SEC data | v2 common-outcome review |
| --- | ---: | ---: | ---: |
| Baseline | 24/24 | 5/7 | 10/16 |
| LangGraph | 24/24 | 6/7 | 13/16 |
| PEV | 24/24 | 7/7 | 6/16 |
| Assisted PEV | 24/24 | 7/7 | 15/16 |

The v1 replay repeats eight fixed cases three times per harness using recorded model and SEC responses. Live v1 uses seven cases per harness with one observation per case and fixed SEC inputs. V2 uses eight development and eight reused holdout tasks with real DeepSeek and fixed SEC inputs. Under its original telemetry-aware rubric, Assisted PEV scored **15/16** (8/8 development, 7/8 holdout), with **9 actual model requests and 5,334 provider-reported tokens**. The other three scored 0/16 under that rubric, which required Assisted PEV telemetry for some checks. The common-outcome column uses a separate scoring method. These are targeted engineering experiments. Reused holdout tasks provide repair regression evidence.

Release follow-up passed **192/192 automated tests**. Cross-process recovery passed **10/10 fault-injection cases** in the deterministic Microsoft PEV path. Direct SEC verification of Microsoft and Alphabet was a separate run that queried four endpoints and verified both issuers. [Evaluation, scoring and reproduction](docs/evaluation.md) · [Original outcomes and failure cases](outputs/p3-e006/README.md) · [Release validation](outputs/p4-e005-fix/README.md)

## Quick Start

Install uv and run these commands in the repository root. The lockfile specifies the Python 3.12 environment and dependencies.

The archived demo can run on Windows, macOS and Linux. PEV checkpoints (`--checkpoint-dir`, `--resume-task`, `--checkpoint-status` and `--pause-after`) require macOS or Linux. In Windows PowerShell, put each CLI command on one line and omit the Bash continuation backslashes.

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

Open the local terminal, select **微软与 Alphabet**, and click **执行研究**. The default mode **归档数据演示** uses bundled SEC data and requires no credentials. The terminal UI is currently in Chinese. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) · [Open local terminal](http://127.0.0.1:8514)

```bash
uv run --locked --offline python -m finanalyst_agent \
  --llm-agent-prompt "Compare MSFT and Alphabet FY2024–FY2025 revenue and free cash flow." \
  --archived --report-format html --report-format excel --report-dir outputs/demo
```

For live research, create `.env` from the template once, fill in `SEC_USER_AGENT` with your EDGAR contact name and email, and set `DEEPSEEK_API_KEY` for assisted planning. Use your existing `.env` if configured.

```bash
test -f .env || cp .env.example .env
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

Choose **实时 SEC 研究** in the UI, search for a company name, ticker or CIK, and add the matches to the company selection. In the CLI, pass `--env-file .env` to uv, omit `--archived`, and identify issuers explicitly (for example, `$NVDA` and `$WMT` in a quoted prompt). SEC receives the EDGAR contact. DeepSeek receives the research prompt and planning instructions when called. [Environment template](.env.example) · [UAT scenarios and expected results](docs/uat.md) · [SEC access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

## Limitations

The live scope is USD US-GAAP consolidated facts from up to three complete original 10-K fiscal years per issuer. Comparisons retain reported fiscal-year labels and actual periods. Metrics with missing or incompatible tags remain unavailable. Financial, insurance and real-estate issuers, regulated utilities and unknown SIC codes require their own accounting policies. The archived demonstration still covers Microsoft, Alphabet and Apple. SEC availability and planner errors can affect coverage. SQLite recovery covers the deterministic Microsoft PEV path. The product focuses on historical research. [Verified issuer scope and failures](outputs/p4-ext-001/README.md) · [Architecture](docs/architecture.md)

## Roadmap

Planned directions are deeper multi-step research with evidence and coverage checks, valuation workflows with explicit assumptions, and additional listed issuers after their filings and fiscal calendars are validated.

Original project code and documentation are licensed under MIT. Third-party materials retain their respective terms. [License](LICENSE) · [Release record and data provenance](docs/release.md)
