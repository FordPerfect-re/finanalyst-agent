# Architecture

[中文演进记录](product-architecture.md) · [Metric definitions](financial-metrics.md) · [Evaluation](evaluation.md)

```mermaid
flowchart TB
    UI["Streamlit session"] --> Core["run_research"]
    CLI["CLI"] --> Core
    Core --> Plan["Deterministic rules or bounded JSON planning"]
    Plan --> Request["Request coverage check"]
    Request --> Tools["Isolated registry for each requested issuer"]
    Live["SEC Submissions and Company Facts"] --> Tools
    Archive["Checked-in SEC analysis snapshots"] --> Tools
    Tools --> Verify["Verify filing identity, facts, calculations and claims"]
    Verify --> Coverage["Company and task coverage"]
    Coverage --> Out["Answer, HTML, Excel, JSON and execution trace"]
```

## Execution

[run_research](../finanalyst_agent/research.py) is the public task boundary. The `pev-assisted` product path selects one plan for the shared peer scope and uses separate data tools and verification for each issuer. Alphabet's two ticker aliases resolve to the same company and consolidated accounts.

Covered prompts follow local rules. Ambiguous or compound prompts can use the DeepSeek adapter to produce an allowlisted JSON plan. The adapter sends the question and planning constraints. A plan that omits a recognized requirement or exceeds the supported scope stops before data access. Tool and model budgets apply across the task. The deterministic verifier checks the claim value, units, dates and accessions against evidence. It uses the common financial engine to recompute supplied annual metrics.

The [data layer](../finanalyst_agent/edgar.py) retrieves Submissions and Company Facts per issuer. It selects original Form 10-K accessions for recent complete years, exact duration or balance dates, USD units and issuer-specific XBRL aliases. The finance engine uses whole-dollar inputs and Decimal calculations. Each output retains actual fiscal periods, missing-value reasons and filing provenance.

## Data modes

| Mode | Financial inputs | Model behavior |
| --- | --- | --- |
| Archived | Checked-in P4-E002 snapshots, revalidated on every task | Covered deterministic requests execute offline |
| Live | Current SEC Submissions and Company Facts for each issuer | Covered deterministic requests run directly. Complex requests can use bounded DeepSeek planning |
| Benchmark replay | Frozen SEC inputs and scripted model transport | Uses the original fixtures and scoring |
| Live-model benchmark | Frozen SEC inputs | Uses real DeepSeek calls for the cases that require the model |

SEC failures and unavailable data remain visible in company-level coverage. Verified company results can still be delivered after another company fails. Archived and live results carry distinct origins in reports and execution traces.

## Interfaces and artifacts

The Streamlit UI uses the report JSON to draw charts and populate tables. Session State retains the last task and its downloads. Page reruns, tab changes and identical submissions reuse that result. An explicit retry starts a new task. Browser reloads create a new session.

The report bundle carries an artifact type, MIME type and path for each file. The self-contained HTML and native Excel charts consume the same canonical financial values as `report-data.json`. The trace records model attempts, reported usage, verifier results, tool outcomes and coverage. Financial facts are presented as historical observations or arithmetic. The data does not attribute changes to business causes, predict outcomes or value securities.

The historical `baseline`, `langgraph`, and `pev` harnesses remain selectable for comparison. The SQLite recovery path covers deterministic MSFT PEV tasks through the explicit checkpoint CLI, including replay around finite committed stages. [Historical architecture and recovery evidence](../outputs/p3-e004/README.md)
