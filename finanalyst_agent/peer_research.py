"""Run a shared research plan against isolated SEC company evidence."""

import re
from dataclasses import replace

from langsmith import tracing_context

from .agent_loop import DEFAULT_MAX_ROUNDS, DEFAULT_MAX_TOOL_CALLS, VerificationRecord, _Stop, _new_run_state
from .finance_verification import _MONEY_LABELS, _cell, reconciliation_notes
from .issuers import mentioned_issuers
from .pev_harness import _GRAPH, _Context, _finish, _prepare_plan
from .research_plan import METRICS, plan_research
from .run_trace import report_relative_path
from .task_coverage import CompanyCoverage, TaskCoverage
from .edgar import filing_index_url


def run_peer_research(
    model, registry, prompt, issuers, *, max_rounds=DEFAULT_MAX_ROUNDS,
    max_tool_calls=DEFAULT_MAX_TOOL_CALLS, max_model_requests=None, bundle_delivery=False,
):
    """Plan once, then reuse PEV with an issuer-scoped verification context."""
    run = _new_run_state(model, max_rounds, max_tool_calls, max_model_requests)
    scope = "PEERS" if len(issuers) > 1 else issuers[0].ticker
    context = _Context(model, registry, prompt, assisted=True, product=True, company_scope=scope,
                       bundle_delivery=bundle_delivery, dynamic_scope=any(i.year_end is None for i in issuers),
                       issuers=issuers)
    with tracing_context(enabled=False):
        prepared = _prepare_plan(run, context)
        prepared["run"] = run
        planning = prepared["planning"]
        planning["companies"] = tuple(issuer.ticker for issuer in issuers)
        if "stop" in prepared:
            task = planning.get("decision")
            if task in ("clarify", "unsupported"):
                prepared["stop"] = _Stop(
                    "scope_unavailable",
                    "请明确已选公司的共同完整财年和指标。"
                    if task == "clarify" else "请求包含未支持的公司、期间或指标。",
                    task,
                )
            return _record_blocked(prepared, context, issuers), ()

        plan = prepared["plan"]
        if plan.task_type == "chat":
            if len(issuers) > 1 and re.search(r"比较|对比|同业|\b(?:compare|versus|vs)\b", prompt, re.I):
                prepared["stop"] = _Stop("scope_unavailable", "请明确要比较的共同财年和指标。", "peer_shared_scope")
                return _record_blocked(prepared, context, issuers), ()
            return _GRAPH.invoke(prepared, {"recursion_limit": 10}, context=context)["result"], ()
        if len(issuers) > 1 and (plan.response_format != "markdown" or _separate_scopes(prompt, issuers)):
            prepared["stop"] = _Stop("scope_unavailable", "同业比较需要共同的财年和指标，并以正文或分公司工作簿交付。",
                                     "peer_shared_scope")
            return _record_blocked(prepared, context, issuers), ()

        results = []
        for index, issuer in enumerate(issuers):
            state = {**prepared, "plan": replace(plan, company=issuer.ticker)}
            issuer_context = replace(context, issuer=issuer, reserve_analysis_tools=len(issuers) - index - 1)
            output = _GRAPH.invoke(state, {"recursion_limit": 10}, context=issuer_context)
            results.append((issuer, output))

    report_inputs = tuple(output["report_input"] for _, output in results if "report_input" in output)
    if len(issuers) == 1:
        issuer, output = results[0]
        result = output["result"]
        return replace(result, coverage=replace(result.coverage, companies=(_company_coverage(issuer, output),))), report_inputs
    return _combine(run, prepared, results), report_inputs


def _separate_scopes(prompt, scope):
    """Reject independently specified year/metric clauses for different issuers."""
    clauses = {}
    for text in re.split(r"[,，;；。\n]|\b(?:and|whereas|versus|vs\.?|with)\b", prompt, flags=re.I):
        issuers = tuple(dict.fromkeys((*mentioned_issuers(text), *(
            issuer for issuer in scope if issuer.year_end is None
            and any(re.search(r"(?<![\w.])" + re.escape(name) + r"(?![\w.])", text, re.I)
                    for name in (issuer.ticker, issuer.name))
        ))))
        if len(issuers) == 1:
            plan = plan_research(text, company_scope=issuers[0].ticker, dynamic_scope=issuers[0].year_end is None)
            if plan.metrics or plan.fiscal_years:
                clauses[issuers[0]] = (plan.fiscal_years, frozenset(plan.metrics))
    return len(set(clauses.values())) > 1


def _record_blocked(state, context, issuers):
    result = _finish(state, context)
    coverage = result.coverage
    if coverage.status == "not_applicable":
        coverage = TaskCoverage("incomplete", unmet=(state["stop"].error or state["stop"].termination,))
    return replace(result, coverage=replace(coverage, companies=tuple(
        CompanyCoverage(issuer.ticker, "incomplete", unmet=coverage.unmet) for issuer in issuers
    )))


def _company_coverage(issuer, output):
    result = output["result"]
    coverage = result.coverage
    periods = output["verified"][0].periods if "verified" in output else {}
    return CompanyCoverage(issuer.ticker, coverage.status,
                           tuple((year, *periods[year]) for year in coverage.delivered_years),
                           coverage.delivered_metrics, coverage.unavailable, coverage.unmet)


def _combine(run, prepared, results):
    plan = prepared["plan"]
    companies = tuple(_company_coverage(issuer, output) for issuer, output in results)
    status = ("complete" if all(company.status == "complete" for company in companies)
              else "partial" if any(company.status in ("complete", "partial") for company in companies)
              else "incomplete")
    years = set.intersection(*({year for year, _, _ in company.fiscal_periods} for company in companies))
    metrics = tuple(metric for metric in plan.metrics if all(metric in company.delivered_metrics for company in companies))
    coverage = TaskCoverage(
        status, prepared["requirements"], tuple(sorted(years)), metrics,
        tuple(f"{company.ticker}:{reason}" for company in companies for reason in company.unavailable),
        tuple(f"{company.ticker}:{reason}" for company in companies for reason in company.unmet),
        companies,
    )
    sections = []
    if plan.delivery != "excel_path":
        sections.append("同业比较按各公司实际披露的完整财年列示。相同 FY 标签的起止日期可能不同，金额未作日历年或周数调整。")
        sections.extend(_comparison(plan, results))
    for (issuer, output), company in zip(results, companies, strict=True):
        result = output["result"]
        if company.unmet or company.unavailable:
            codes = "、".join((*company.unmet, *company.unavailable))
            sections.append(f"- {issuer.display_name} 未完全交付：{codes}。")
            if "verified" not in output and result.text:
                sections.append(result.text)
        if plan.delivery != "excel_path" and plan.reconcile and "verified" in output:
            changes = reconciliation_notes(output["verified"][1])
            if changes:
                sections.append(" ".join((issuer.display_name, *changes)))
    for execution in run.executions:
        if path := report_relative_path(execution):
            sections.append(path.as_posix() if plan.delivery == "excel_path" else f"- Excel：`{path.as_posix()}`")

    records = [output["result"].verification for _, output in results]
    verification = VerificationRecord(
        "verified" if all("verified" in output for _, output in results) else "unverified",
        sum(item.checks for item in records), sum(item.corrections for item in records),
        tuple(dict.fromkeys(issue for item in records for issue in item.issues)),
    )
    separator = "\n" if plan.delivery == "excel_path" and status == "complete" else "\n\n"
    result = run.finish("completed" if status == "complete" else "peer_coverage_incomplete",
                        separator.join(sections), None if status == "complete" else "peer_coverage",
                        verification=verification, planning=prepared["planning"])
    return replace(result, coverage=coverage)


def _comparison(plan, results):
    verified = [output["verified"] for _, output in results if "verified" in output]
    years = sorted({claim.year for _, claims in verified for claim in claims if claim.from_year is None})
    if not years:
        return []
    headings = ["财年", "公司", "实际财务期间", *(METRICS[metric][0] for metric in plan.metrics)]
    lines = ["| " + " | ".join(headings) + " |", "| " + " | ".join("---" for _ in headings) + " |"]
    for year in years:
        for evidence, claims in verified:
            values = {claim.metric: claim for claim in claims if claim.year == year and claim.from_year is None}
            if values:
                row = [f"FY{year}", evidence.issuer.display_name, " 至 ".join(evidence.periods[year]),
                       *(_cell(values[metric]) for metric in plan.metrics)]
                lines.append("| " + " | ".join(row) + " |")
    sources = []
    for evidence, claims in verified:
        cited = {accession for claim in claims for accession in claim.accessions}
        links = [f"FY{year} [{accession}]({filing_index_url(accession, evidence.issuer)})"
                 for year, accession in sorted(evidence.filings.items()) if accession in cited]
        sources.append(f"- {evidence.issuer.display_name}：" + "、".join(links))
    notes = ["金额单位为" + _MONEY_LABELS[plan.money_unit] + "。", "\n".join(lines), "SEC 10-K 来源\n" + "\n".join(sources)]
    if any(evidence.issuer.ticker == "GOOGL" for evidence, _ in verified) and {
        "gross_profit_margin", "gross_profit"
    }.intersection(plan.metrics):
        notes.append("Alphabet 毛利润由申报营业收入减申报营业成本计算，毛利率以该差额除以收入。")
    return notes
