"""Task-scoped entry point for CLI and application clients."""

import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from .agent_harness import HARNESSES, get_agent_runner
from .agent_loop import AgentResult, configuration_failure
from .deepseek_adapter import DeepSeekTextModel
from .financial_tools import create_financial_tools
from .llm import LLMError, MultiTurnToolCallingModel, create_text_model
from .edgar import SECRequestError, sec_error_code
from .issuers import (
    ARCHIVED_ISSUERS, MSFT, Issuer, explicit_company_references, known_issuer, load_directory,
    mentioned_issuers, mentions_live_company_alias, remove_company_references, resolve_filing_cik, resolve_issuer,
)
from .research_archive import read_archived_analysis
from .research_report import ReportBundle, export_bundle, mark_delivery_gaps
from .research_plan import unresolved_company_scope, unsupported_financial_scope
from .run_trace import report_relative_path
from .task_coverage import TaskCoverage, report_formats_for


DEFAULT_HARNESS = "pev-assisted"


@dataclass(frozen=True)
class ResearchResult:
    harness: str
    run: AgentResult
    reports: tuple[Path, ...]
    registered_tools: frozenset[str]
    bundle: ReportBundle | None = None

    @property
    def status(self) -> str:
        return self.run.task_status


def run_research(
    prompt: str, *, sec_user_agent: str = "", report_root: Path | None = None,
    harness: str = DEFAULT_HARNESS, model: MultiTurnToolCallingModel | None = None,
    report_formats: tuple[str, ...] = (),
    archived: bool = False,
    companies: tuple[str | Issuer, ...] = (),
    **limits,
) -> ResearchResult:
    """Run a task and optionally build a versioned HTML/Excel/JSON research bundle."""
    if not prompt.strip():
        raise ValueError("Research prompt must not be blank.")
    if harness not in HARNESSES:
        raise ValueError(f"Unknown Agent harness: {harness}")
    if any(kind not in ("html", "excel") for kind in report_formats):
        raise ValueError("Research report formats must be html or excel. JSON accompanies both.")
    if report_formats and harness != DEFAULT_HARNESS:
        raise ValueError("Research bundles require the product harness.")
    implicit = report_formats_for(prompt, bundle=bool(report_formats)) if harness == DEFAULT_HARNESS else ()
    kinds = tuple(dict.fromkeys((*report_formats, *implicit)))
    if kinds and report_root is None:
        raise ValueError("Research bundles require report_root.")
    if archived and not kinds:
        raise ValueError("Archived demonstration is available for research bundles.")
    if companies and harness != DEFAULT_HARNESS:
        raise ValueError("Company selection requires the product harness.")
    issuers = (MSFT,)
    if harness == DEFAULT_HARNESS:
        try:
            issuers = _research_scope(prompt, companies, archived=archived, contact=sec_user_agent)
        except SECRequestError as error:
            return _blocked(harness, error.code, str(error))
        except ValueError as error:
            return _blocked(harness, "issuer_scope", str(error))
        except (OSError, KeyError, TypeError, EOFError) as error:
            code = sec_error_code(error)
            return _blocked(harness, code, str(SECRequestError(code)))
        if semantic_issue := unsupported_financial_scope(prompt, issuers):
            return _blocked(harness, *semantic_issue)
        if len(issuers) > 12:
            return ResearchResult(harness, configuration_failure("Select up to 12 distinct SEC issuers per run."),
                                  (), frozenset())
        if any(issuer.year_end is None for issuer in issuers):
            limits.setdefault("max_tool_calls", max(4, len(issuers) * (1 if kinds else 2)))
    tool_options = {"snapshot_loader": read_archived_analysis} if archived else {}
    registry = create_financial_tools(sec_user_agent, report_root=None if kinds else report_root,
                                      issuers=issuers, **tool_options)
    registered = frozenset(tool.name for tool in registry.definitions())
    if archived:
        model = _UnconfiguredReportPlanner("归档演示仅支持规则可直接识别的完整财年和指标。")
    if model is None:
        try:
            model = create_text_model()
            if not isinstance(model, DeepSeekTextModel):
                raise LLMError("configuration", "--llm-agent-prompt requires LLM_PROVIDER=deepseek.")
        except (ValueError, LLMError) as error:
            if harness != DEFAULT_HARNESS:
                return ResearchResult(harness, configuration_failure(str(error)), (), registered)
            model = _UnconfiguredReportPlanner()

    scoped_msft = harness == DEFAULT_HARNESS and MSFT not in mentioned_issuers(prompt)
    if kinds or issuers != (MSFT,) or scoped_msft:
        from .peer_research import run_peer_research

        run, report_inputs = run_peer_research(model, registry, prompt, issuers, bundle_delivery=bool(kinds), **limits)
        if kinds:
            run = replace(run, planning={**(run.planning or {}), "data_mode": "archived" if archived else "sec"})
            bundle = export_bundle(report_root, kinds, report_inputs, run.coverage, archived=archived, issuers=issuers)
            if bundle.missing_formats:
                run = replace(run, coverage=mark_delivery_gaps(run.coverage, bundle.missing_formats,
                                                               has_data=bool(report_inputs)),
                              error=run.error or "report_delivery")
            return ResearchResult(harness, run, tuple(artifact.path for artifact in bundle.artifacts
                                                      if artifact.format == "excel"), registered, bundle)
    else:
        if harness == DEFAULT_HARNESS:
            limits = {**limits, "product": True}
        run = get_agent_runner(harness)(model, registry, prompt, **limits)
    paths = () if report_root is None else tuple(dict.fromkeys(
        report_root.absolute() / path
        for execution in run.executions if (path := report_relative_path(execution)) is not None
    ))
    reports = tuple(path for path in paths if path.is_file() and path.resolve() == path)
    if len(paths) != len(reports) and run.coverage is not None:
        coverage = run.coverage
        has_answer = coverage.requested is not None and coverage.requested.delivery == "excel"
        missing = {path.name.split("_", 1)[0] for path in paths if path not in reports}
        companies = tuple(
            replace(company, status="partial" if has_answer else "incomplete",
                    unmet=(*company.unmet, "excel:missing_report"))
            if company.ticker in missing else company for company in coverage.companies
        )
        gaps = (tuple(f"{ticker}:excel:missing_report" for ticker in sorted(missing))
                if companies else ("excel:missing_report",))
        coverage = replace(coverage, status="partial" if has_answer or reports else "incomplete",
                           unmet=(*coverage.unmet, *gaps), companies=companies)
        run = replace(run, coverage=coverage)
    if run.coverage is None:
        run = replace(run, coverage=TaskCoverage("not_checked"))
    return ResearchResult(harness, run, reports, registered)


def _blocked(harness, code, message):
    run = configuration_failure(message)
    # Preserve the readable diagnostic for CLI and surface a stable coverage reason.
    run = replace(run, coverage=TaskCoverage("incomplete", unmet=(code,)))
    return ResearchResult(harness, run, (), frozenset())


def _research_scope(prompt, companies, *, archived, contact):
    text = unicodedata.normalize("NFKC", prompt)
    references = explicit_company_references(text)
    known = mentioned_issuers(text)
    selected = []
    for selection in companies:
        if isinstance(selection, Issuer):
            selected.append(selection)
        elif issuer := known_issuer(selection):
            selected.append(issuer)
        elif not archived:
            selected.append(resolve_filing_cik(selection, contact) if selection.isascii() and selection.isdecimal()
                            else resolve_issuer(selection, user_agent=contact))
        else:
            raise ValueError("归档演示仅包含微软、Alphabet 和苹果。请切换到实时 SEC 研究。")

    detected = list(known)
    unresolved = []
    for ref in references:
        issuer = known_issuer(ref) or next(
            (item for item in selected if ref.upper() == item.ticker or ref.zfill(10) == item.cik), None)
        if issuer is None and not archived and ref.isascii() and ref.isdecimal():
            issuer = resolve_filing_cik(ref, contact)
        if issuer is None:
            unresolved.append(ref)
        else:
            detected.append(issuer)

    scope = tuple(dict.fromkeys((*selected, *detected)))
    if archived and (mentions_live_company_alias(text) or unresolved or
                     not scope or set(scope) - set(ARCHIVED_ISSUERS) or unresolved_company_scope(text, scope)):
        raise ValueError("归档演示仅包含微软、Alphabet 和苹果。请确认所有公司。其他公司请切换到实时 SEC 研究。")
    if not archived and (unresolved or not scope or unresolved_company_scope(text, scope)):
        if contact:
            detected.extend(load_directory(contact).mentioned(remove_company_references(text, scope)))
            scope = tuple(dict.fromkeys((*selected, *detected)))
        elif unresolved:
            raise ValueError(f"Unknown SEC company identifier: {unresolved[0]}")
    if not scope or unresolved_company_scope(text, scope):
        raise ValueError("Specify a SEC-listed company name, ticker or CIK.")
    if selected and {issuer.cik for issuer in detected} - {issuer.cik for issuer in selected}:
        raise ValueError("问题中的公司与所选公司不同，请统一研究范围。")
    return tuple({issuer.cik: issuer for issuer in scope}.values())


class _UnconfiguredReportPlanner:
    """Let deterministic report plans run without a model provider."""

    def __init__(self, message="Set LLM_PROVIDER=deepseek for research requests that require assisted planning."):
        self.message = message

    def plan_json(self, prompt):
        raise LLMError("configuration", self.message)
