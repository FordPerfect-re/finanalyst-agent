# FinAnalyst Agent architecture

[中文技术说明](product-architecture.md) · [Metric definitions](financial-metrics.md) · [Report evidence and reproduction](demos.md)

![Streamlit and CLI enter issuer and scope confirmation, then use a deterministic or DeepSeek-assisted plan. The validated plan drives issuer-scoped PEV execution, financial evidence checks and coverage-aware delivery.](images/architecture-en.svg)

## From a question to a report

1. **Confirm the request.** The [Streamlit terminal](../streamlit_app.py#L446) and [CLI](../finanalyst_agent/__main__.py) call [`run_research()`](../finanalyst_agent/research.py#L40). The entry point confirms issuers, deduplicates by CIK and checks accounting scope. Unresolved or ambiguous issuers need a name, ticker or CIK. Confirmed CIKs can use Submissions directly. Directory lookup serves requests that need identity resolution. [Issuer resolution](../finanalyst_agent/issuers.py) · [Request semantics](../finanalyst_agent/research_plan.py)
2. **Validate the plan.** Covered queries use deterministic rules. Eligible, more complex live requests may use DeepSeek to propose bounded JSON. The program validates schema, supported metrics, fiscal years, delivery and recognized requirements before running financial tools. The model's job ends at planning. [Planner contract](../finanalyst_agent/assisted_planner.py)
3. **Execute with issuer-specific evidence.** The bundle path prepares one plan for the shared scope and invokes LangGraph Plan–Execute–Verify per issuer. The tool registry reads live SEC Submissions and Company Facts or bundled SEC analysis snapshots. Decimal calculations use financial statement inputs. [Issuer execution](../finanalyst_agent/peer_research.py) · [PEV graph](../finanalyst_agent/pev_harness.py) · [SEC adapter](../finanalyst_agent/edgar.py) · [Finance engine](../finanalyst_agent/financial_engine.py)
4. **Check and deliver.** The verifier checks issuer identity, periods, units, evidence and calculated claims. Task coverage tracks companies, periods, metrics and files. Verified results can be delivered with explicit gaps. HTML, Excel, JSON and the workbench share the structured report values. [Verifier](../finanalyst_agent/finance_verification.py) · [Coverage](../finanalyst_agent/task_coverage.py) · [Report bundle](../finanalyst_agent/research_report.py)

## Financial and operating boundaries

- The SEC adapter matches consolidated USD US GAAP facts to original 10-K accessions and actual fiscal periods. A fiscal-year label can refer to different dates or week counts across issuers. Company Facts has limited evidence for custom tags and statement presentation.
- For dynamic issuers, the adapter prefers the original total-revenue fact. Contract revenue, net sales and other income are distinct concepts. The constrained contract-revenue fallback checks for a different reported basis and requires same-filing equivalence for mixed-tag comparisons. Conflicting amounts for the same selected concept and filing context stop that analysis. Unavailable inputs flow through as missing values. [Revenue selection](../finanalyst_agent/edgar.py#L383) · [Metric definitions](financial-metrics.md)
- Internal consistency checks verify calculations against the application's extracted inputs. Independent financial checks compare selected values and calculations with the original filings. [Filing evidence](demos.md)
- Live SEC access requires a valid contact and surfaces request failures. Archived mode is explicit and covers Microsoft, Alphabet and Apple. The Walmart example uses captured SEC responses and the live code path in replay. A Fastenal case was validated with live SEC access from search through downloads. [Run modes and examples](demos.md)

[Historical experiments and evaluation](evaluation.md) are scoped to their recorded fixtures, rubrics and run conditions.
