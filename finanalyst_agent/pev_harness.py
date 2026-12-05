"""LangGraph orchestration for planned, verified MSFT work."""

import json
from dataclasses import asdict, dataclass, replace
from decimal import DecimalException
from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from .agent_loop import (
    DEFAULT_MAX_ROUNDS,
    DEFAULT_MAX_TOOL_CALLS,
    AgentResult,
    VerificationRecord,
    _RunState,
    _Stop,
    _execute_tool,
    _new_run_state,
    _request_turn,
)
from .finance_verification import (
    Claim, Evidence, VerifiedAnalysis, build_claims, read_evidence, render_answer, select_years, verify_claims,
)
from .assisted_planner import PlanValidationError, PlanningModel, model_prompt, requested_years, route_request, validate_plan
from .financial_tools import ToolRegistry, analysis_tool_name, report_tool_name
from .issuers import MSFT, Issuer
from .llm import MultiTurnToolCallingModel, ToolCall
from .research_plan import ResearchPlan, plan_research
from .run_trace import report_relative_path
from .task_coverage import Requirements, TaskCoverage, extract_requirements


class PEVState(TypedDict, total=False):
    run: _RunState
    plan: ResearchPlan
    payload: dict
    evidence: Evidence
    years: tuple[int, ...]
    claims: tuple[Claim, ...]
    stop: _Stop
    checks: int
    corrections: int
    issues: tuple[str, ...]
    verification_status: str
    planning: dict
    requirements: Requirements
    coverage_gaps: tuple[str, ...]
    report_delivered: bool
    delivery_attempted: bool
    bundle_delivery: bool


class _Output(TypedDict):
    result: AgentResult
    verified: NotRequired[tuple[Evidence, tuple[Claim, ...]]]
    report_input: NotRequired[VerifiedAnalysis]


@dataclass(frozen=True)
class _Context:
    model: MultiTurnToolCallingModel
    registry: ToolRegistry
    prompt: str
    assisted: bool = False
    product: bool = False
    issuer: Issuer = MSFT
    company_scope: str | None = None
    reserve_analysis_tools: int = 0
    bundle_delivery: bool = False
    dynamic_scope: bool = False
    issuers: tuple[Issuer, ...] = (MSFT,)


def _planner(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    context = runtime.context
    if "plan" in state:
        return _planned(state["plan"])
    if not context.assisted:
        return _planned(plan_research(context.prompt))
    return _prepare_plan(state["run"], context)


def _prepare_plan(run: _RunState, context: _Context) -> PEVState:
    scope = {"company_scope": context.company_scope, "report_scope": context.bundle_delivery,
             "dynamic_scope": context.dynamic_scope}
    route, plan = route_request(context.prompt, **scope)
    rule_plan = plan_research(context.prompt, **scope) if context.product else plan
    product_state = {}
    requirements = None
    if context.product and route == "chat":
        return {"coverage_gaps": ("missing_research_scope",), "planning": {"route": "unsupported", "input_bytes": 0},
                **_unverified("missing_research_scope", "请指定合并财务指标或明确请求完整财年研究报告。")}
    if context.product and route != "chat":
        requirements = extract_requirements(context.prompt, rule_plan, requested_years(context.prompt),
                                            report_scope=context.bundle_delivery, issuers=context.issuers)
        product_state["requirements"] = requirements
        issue = None
        if requirements.conflicting:
            issue = "conflicting_request"
        elif requirements.unsupported_delivery:
            issue = "unsupported_delivery"
        elif (requirements.recent_count or 0) > 3:
            issue = "fiscal_years"
        if issue:
            return {**product_state, "coverage_gaps": (issue,), "planning": {"route": "unsupported", "input_bytes": 0},
                    **_unverified(issue, "请求的财年或交付方式无法按当前产品范围完整满足。")}
        if route == "fast" and requirements.plan_gaps(plan):
            route = "assisted"
    metadata = {"route": route, "input_bytes": 0}
    if route == "assisted":
        try:
            prompt = model_prompt(context.prompt, product=context.product, company_scope=context.company_scope, rule_plan=rule_plan)
        except ValueError:
            return {**product_state, "planning": metadata,
                    **_unverified("planning_input_limit", "请求过长，请缩短研究目标。")}
        metadata["input_bytes"] = len(prompt.encode())
        turn = _request_turn(PlanningModel(context.model), (), prompt, run, 1)
        if isinstance(turn, _Stop):
            return {**product_state, "run": run, "planning": metadata,
                    **_unverified(turn.termination, "模型未能生成可用研究计划。", termination=turn.termination)}
        try:
            if turn.calls or turn.text is None:
                raise ValueError("Unexpected planner tool call.")
            plan = validate_plan(turn.text, context.prompt, product_assisted=context.product,
                                 recent_count=requirements.recent_count if requirements else None,
                                 **scope)
        except (TypeError, ValueError, RecursionError) as error:
            if context.product:
                metadata["rejection_stage"] = error.stage if isinstance(error, PlanValidationError) else "schema"
            return {**product_state, "run": run, "planning": metadata,
                    **_unverified("invalid_research_plan", "计划未通过范围或结构校验，请明确财年、指标和交付方式。")}
    if requirements and plan.task_type in ("query", "research", "report"):
        if requirements.delivery == plan.delivery == "excel_path":
            plan = replace(plan, metrics=requirements.metrics)
        gaps = requirements.plan_gaps(plan)
        if rule_plan.response_format == "revenue_json":
            if plan.metrics == ("revenue",) and plan.delivery == "answer":
                plan = replace(plan, response_format="revenue_json")
            else:
                gaps += ("response_format",)
        if gaps:
            metadata["rejection_stage"] = "coverage"
            return {**product_state, "coverage_gaps": gaps, "planning": metadata,
                    **_unverified("request_coverage", "研究计划遗漏请求项。未执行取数或生成报告。")}
    metadata["decision"] = plan.task_type if plan.task_type in ("clarify", "unsupported", "chat") else "execute"
    if metadata["decision"] == "execute":
        metadata["plan"] = asdict(plan)
    return {**product_state, "run": run, "planning": metadata, **_planned(plan)}


def _planned(plan: ResearchPlan) -> PEVState:
    if plan.task_type == "unsupported":
        if plan.company == "MSFT":
            return {"plan": plan, "stop": _Stop(
                "completed", "当前只支持微软（MSFT）已披露的完整财年及可核验指标。所请求的期间或指标超出已支持范围。",
            )}
        return {"plan": plan, "stop": _Stop(
            "completed", f"当前 SEC 财务分析和 Excel 导出只支持微软（MSFT），无法查询 {plan.company} 或生成其报告。",
        )}
    if plan.task_type == "clarify":
        return {"plan": plan, "stop": _Stop(
            "completed", "当前支持微软（MSFT）的完整财年财报。请明确公司、所需指标和财年（例如 FY2026 营业收入）。",
        )}
    return {"plan": plan}


def _unverified(reason: str, message: str, *, termination: str = "verification_failed") -> PEVState:
    return {"stop": _Stop(termination, f"未验证：{message}", reason), "verification_status": "unverified"}


def _executor(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    return {"run": state["run"], **_execute(state, runtime)}


def _execute(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    context, run = runtime.context, state["run"]
    if state["plan"].task_type == "chat":
        turn = _request_turn(context.model, (), context.prompt, run, 1)
        if isinstance(turn, _Stop):
            if turn.termination == "model_request_limit":
                return _unverified("model_request_limit", "模型请求预算已用尽。", termination=turn.termination)
            return {"stop": turn}
        if turn.calls:
            return _unverified("unplanned_tool", "模型请求了规划外工具，未执行。", termination="invalid_tool_call")
        return {"stop": _Stop("completed", turn.text)}

    if len(run.executions) >= run.max_tool_calls:
        return _unverified("tool_limit", "工具调用预算已用尽。", termination="tool_limit")
    name = analysis_tool_name(context.issuer)
    call_id = f"plan-{name}" if context.company_scope else "plan-analysis"
    execution = _execute_tool(context.registry, run, ToolCall(call_id, name, "{}"), 0)
    if execution.error_code == "call_id_mismatch":
        return _unverified("call_id_mismatch", "财务工具返回了不匹配的调用标识。", termination="invalid_tool_call")
    if execution.error_code is not None:
        reason = execution.result.detail_code or execution.error_code
        message = {
            "sec_timeout": "SEC 取数超时",
            "sec_network": "SEC 网络连接中断",
            "sec_http": "SEC 响应未成功",
            "sec_configuration": "缺少 SEC 联系信息",
            "sec_forbidden": "SEC 拒绝访问（HTTP 403）",
            "sec_rate_limited": "SEC 请求受限（HTTP 429）",
            "sec_service_error": "SEC 服务暂时不可用（HTTP 5xx）",
            "sec_response": "SEC 响应无法解析或缺少必需字段",
            "sec_not_found": "SEC 未找到申报数据（HTTP 404）",
            "revenue_tag_conflict": "申报收入标签口径冲突",
            "archive_unavailable": "归档数据无法读取",
            "industry_not_supported": "该行业需要专用会计口径，未执行通用财务分析",
            "reporting_basis_not_supported": "未找到支持的 US GAAP 合并事实",
            "annual_period_unavailable": "未找到可验证的完整财年",
            "fiscal_year_conflict": "不同原始 10-K 期间对应同一 SEC 财年标签",
        }.get(reason, "财务数据获取失败")
        # The error disclosure is a completed response to the task. The financial data remains unavailable.
        company = "微软" if not context.company_scope else context.issuer.display_name
        return {"stop": _Stop("completed", f"{message}，无法核实所请求的{company}财务数据。本次未导出报告。", reason),
                "verification_status": "data_unavailable"}
    try:
        payload = json.loads(execution.result.content)["data"]
    except (TypeError, ValueError, KeyError):
        return {"issues": ("source_data",), **_unverified("source_data", "财务工具未返回有效的分析数据。")}
    return {"payload": payload}


def _verification(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    plan = state["plan"]
    checks = state.get("checks", 0) + 1
    try:
        reader_args = () if runtime.context.issuer == MSFT else (runtime.context.issuer,)
        evidence = state.get("evidence") or read_evidence(state["payload"], *reader_args)
    except (KeyError, TypeError, ValueError, DecimalException, AttributeError):
        return {"checks": checks, "issues": ("source_data",),
                **_unverified("source_data", "SEC 财年、来源或数据格式无法通过核验。")}
    try:
        gaps = state.get("coverage_gaps", ())
        if runtime.context.company_scope and plan.fiscal_years:
            years = tuple(year for year in plan.fiscal_years if year in evidence.filings)
            missing = tuple(year for year in plan.fiscal_years if year not in evidence.filings)
            if not years:
                return {"checks": checks, "issues": ("fiscal_year",),
                        "coverage_gaps": tuple(f"fiscal_year:FY{year}" for year in missing),
                        **_unverified("fiscal_year", "所请求的财年不在本次 SEC 分析覆盖范围内。")}
            if missing:
                gaps += tuple(f"fiscal_year:FY{year}" for year in missing)
                if plan.reconcile:
                    plan = replace(plan, reconcile=False)
                    gaps += ("reconciliation",)
        else:
            years = select_years(plan, evidence)
        requirements = state.get("requirements")
        if requirements and requirements.recent_count is not None:
            count = requirements.recent_count
            latest = tuple(sorted(evidence.filings))[-count:]
            if plan.fiscal_years and years != latest:
                raise ValueError("Recent fiscal years unavailable.")
            if len(latest) != count:
                if runtime.context.issuer.year_end is not None:
                    raise ValueError("Recent fiscal years unavailable.")
                gaps += ("annual_window_incomplete",)
            years = latest
        elif (runtime.context.issuer.year_end is None and not plan.fiscal_years
              and (plan.task_type != "query" or plan.delivery != "answer") and len(years) < 3):
            gaps += ("annual_window_incomplete",)
    except ValueError:
        return {"checks": checks, "issues": ("fiscal_year",),
                **_unverified("fiscal_year", "所请求的财年不在本次 SEC 分析覆盖范围内。")}

    try:
        claims = state["claims"] if "claims" in state else build_claims(plan, years, evidence)
        issues = verify_claims(plan, years, evidence, claims)
    except (KeyError, TypeError, ValueError, DecimalException):
        issues = ("claim_data",)
        claims = ()
    result: PEVState = {"checks": checks, "years": years, "evidence": evidence, "claims": claims, "plan": plan,
                        "coverage_gaps": tuple(dict.fromkeys(gaps)),
                        "issues": tuple(dict.fromkeys((*state.get("issues", ()), *issues)))}
    if issues:
        if state.get("corrections", 0):
            result.update(_unverified("claims_unverified", "财务陈述在一次修正后仍无法核验。已保留可用分析。"))
        return result
    result["verification_status"] = "verified"
    return result


def _repair(state: PEVState) -> PEVState:
    # Rebuild from the validated evidence, without model requests or financial side effects.
    try:
        claims = build_claims(state["plan"], state["years"], state["evidence"])
    except (KeyError, TypeError, ValueError, DecimalException):
        return {"corrections": 1, **_unverified("correction_failed", "无法从已验证来源重建财务陈述。已保留可用分析。")}
    return {"corrections": 1, "claims": claims}


def _delivery(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    return {"run": state["run"], "delivery_attempted": True, **_deliver(state, runtime)}


def _deliver(state: PEVState, runtime: Runtime[_Context]) -> PEVState:
    plan, years, evidence, run = (state[key] for key in ("plan", "years", "evidence", "run"))
    context = runtime.context
    text = None if plan.delivery == "excel_path" else render_answer(
        plan, years, evidence, state["claims"], include_periods=bool(context.company_scope),
    )
    if context.bundle_delivery:
        return {"stop": _Stop("completed", text), "bundle_delivery": True}
    if plan.delivery == "answer":
        return {"stop": _Stop("completed", text)}
    if set(years) != evidence.filings.keys() or state.get("coverage_gaps"):
        return _report_failure(text, "report_period_unsupported", "Excel 生成器仅支持本次分析中的全部财年。")
    if len(run.executions) + context.reserve_analysis_tools >= run.max_tool_calls:
        return _report_failure(text, "tool_limit", "工具调用预算已用尽。", termination="tool_limit")
    name = report_tool_name(context.issuer)
    call_id = f"plan-{name}" if context.company_scope else "plan-report"
    execution = _execute_tool(context.registry, run, ToolCall(call_id, name, "{}"), 0)
    path = report_relative_path(execution)
    if path is None:
        return _report_failure(text, execution.error_code or "report_path", "未能确认 Excel 报告已生成。")
    path_text = path.as_posix()
    return {"stop": _Stop("completed", path_text if text is None else f"{text}\n\nExcel 报告：`{path_text}`"),
            "report_delivered": True}


def _report_failure(text: str | None, reason: str, message: str, *, termination: str = "delivery_failed") -> PEVState:
    if text is not None:
        message = f"{message}\n\n已核验的财务答复如下。\n\n{text}"
    return _unverified(reason, message, termination=termination)


def _finalize(state: PEVState, runtime: Runtime[_Context]) -> _Output:
    result = _finish(state, runtime.context)
    if runtime.context.company_scope and state.get("delivery_attempted"):
        output: _Output = {"result": result, "verified": (state["evidence"], state["claims"])}
        if state.get("bundle_delivery"):
            output["report_input"] = VerifiedAnalysis(state["evidence"], state["years"], state["payload"])
        return output
    return {"result": result}


def _finish(state: PEVState, context: _Context) -> AgentResult:
    stop = state["stop"]
    verification = VerificationRecord(
        state.get("verification_status", "not_applicable"), state.get("checks", 0),
        state.get("corrections", 0), state.get("issues", ()),
    )
    result = state["run"].finish(stop.termination, stop.text, stop.error,
                                  verification=verification, planning=state.get("planning"))
    if context.product:
        result = replace(result, coverage=_coverage(state))
    return result


def _coverage(state: PEVState) -> TaskCoverage:
    requirements = state.get("requirements")
    if requirements is None:
        if gaps := state.get("coverage_gaps"):
            return TaskCoverage("incomplete", unmet=gaps)
        return TaskCoverage("not_applicable")
    plan = state.get("plan")
    stop = state["stop"]
    if not state.get("delivery_attempted"):
        reason = stop.error or (plan.task_type if plan else stop.termination)
        return TaskCoverage("incomplete", requirements, unmet=state.get("coverage_gaps", (reason,)))
    years = state["years"]
    report_missing = plan.delivery != "answer" and not (state.get("report_delivered") or state.get("bundle_delivery"))
    unavailable = tuple(f"FY{claim.year}:{claim.metric}:{claim.missing_reason}"
                        for claim in state["claims"] if claim.missing_reason)
    unmet = state.get("coverage_gaps", ())
    if report_missing:
        unmet += (f"excel:{stop.error or 'missing_report'}",)
    partial = bool(stop.text and plan.delivery != "excel_path") or state.get("report_delivered", False) or state.get("bundle_delivery", False)
    status = ("partial" if partial else "incomplete") if unmet or unavailable else "complete"
    delivered_years = years if partial else ()
    return TaskCoverage(status, requirements, delivered_years, plan.metrics if partial else (), unavailable, unmet)


def _after_plan(state: PEVState) -> Literal["executor", "finalize"]:
    return "finalize" if "stop" in state else "executor"


def _after_exec_or_repair(state: PEVState) -> Literal["verification", "finalize"]:
    return "finalize" if "stop" in state else "verification"


def _after_verification(state: PEVState) -> Literal["repair", "delivery", "finalize"]:
    if "stop" in state:
        return "finalize"
    return "delivery" if state.get("verification_status") == "verified" else "repair"


_BUILDER = (
    StateGraph(PEVState, context_schema=_Context, output_schema=_Output)
    .add_node("planner", _planner)
    .add_node("executor", _executor)
    .add_node("verification", _verification)
    .add_node("repair", _repair)
    .add_node("delivery", _delivery)
    .add_node("finalize", _finalize)
    .add_edge(START, "planner")
    .add_conditional_edges("planner", _after_plan)
    .add_conditional_edges("executor", _after_exec_or_repair)
    .add_conditional_edges("verification", _after_verification)
    .add_conditional_edges("repair", _after_exec_or_repair)
    .add_edge("delivery", "finalize")
    .add_edge("finalize", END)
)
_GRAPH = _BUILDER.compile()


def run_pev_agent(
    model: MultiTurnToolCallingModel, registry: ToolRegistry, prompt: str,
    *, max_rounds: int = DEFAULT_MAX_ROUNDS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_model_requests: int | None = None,
    assisted: bool = False,
    product: bool = False,
) -> AgentResult:
    run = _new_run_state(model, max_rounds, max_tool_calls, max_model_requests)
    with tracing_context(enabled=False):
        output = _GRAPH.invoke({"run": run}, {"recursion_limit": 10},
                               context=_Context(model, registry, prompt, assisted, product))
    return output["result"]


def run_assisted_pev_agent(model, registry, prompt, **limits):
    return run_pev_agent(model, registry, prompt, assisted=True, **limits)
