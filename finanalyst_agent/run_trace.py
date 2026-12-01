"""Persist execution metadata and recoverable MSFT artifacts for an Agent run."""

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from .agent_loop import AgentResult, MAX_RETRIES_PER_ROUND, ToolExecution


@dataclass(frozen=True)
class RunFiles:
    trace: Path
    partial_analysis: Path | None


def report_relative_path(execution: ToolExecution) -> PurePosixPath | None:
    match = re.fullmatch(r"export_(msft|googl|aapl)_excel", execution.call.name)
    if match is None or execution.error_code is not None:
        return None
    ticker = match[1]
    try:
        path = PurePosixPath(json.loads(execution.result.content)["data"]["path"])
    except (TypeError, ValueError, KeyError):
        return None
    if len(path.parts) == 2 and re.fullmatch(fr"{ticker}-[a-z0-9_]+", path.parts[0]):
        if path.name == f"{ticker.upper()}_Financial_Analysis.xlsx":
            return path
    return None


def persist_run(
    run: AgentResult, root: Path, *, registered_tools: frozenset[str], sec_user_agent: str,
    resume: bool = False,
) -> RunFiles:
    root = root.absolute()
    if root.resolve() != root or re.fullmatch(r"[a-f0-9]{32}", run.run_id) is None:
        raise ValueError("Invalid Agent run directory.")
    directory = root / run.run_id
    if directory.is_symlink():
        raise ValueError("Invalid Agent run directory.")
    directory.mkdir(parents=True, mode=0o700, exist_ok=resume)

    partial_analysis = None
    if run.task_status == "partial_success":
        companies = run.coverage.companies if run.coverage is not None else ()
        if companies:
            names = {f"analyze_{company.ticker.lower()}": company.ticker
                     for company in companies if company.fiscal_periods}
            analyses = {
                names[item.call.name]: json.loads(item.result.content)["data"]
                for item in run.executions if item.call.name in names and item.error_code is None
            }
            if analyses:
                partial_analysis = directory / "company-analyses.json"
                _write_json(partial_analysis, analyses)
        else:
            analysis = next((item for item in run.executions
                             if item.call.name == "analyze_msft" and item.error_code is None), None)
            if analysis is not None:
                partial_analysis = directory / "msft-analysis.json"
                _write_json(partial_analysis, json.loads(analysis.result.content)["data"])

    trace = directory / "trace.json"
    _write_json(trace, _trace_data(run, registered_tools, sec_user_agent, partial_analysis))
    return RunFiles(trace, partial_analysis)


def _trace_data(
    run: AgentResult, registered_tools: frozenset[str], sec_user_agent: str, partial_analysis: Path | None,
) -> dict:
    sensitive = tuple(filter(None, (
        os.getenv("DEEPSEEK_API_KEY", "").strip(), os.getenv("OPENAI_API_KEY", "").strip(),
        sec_user_agent, *sec_user_agent.split(),
    )))

    def identifier(value: str | None) -> str | None:
        if value is None or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value):
            return None
        if value.lower().startswith(("sk-", "bearer")) or any(secret in value for secret in sensitive):
            return None
        return value

    attempts = []
    for item in run.attempts:
        attempts.append({
            "round_number": item.round_number,
            "attempt_number": item.attempt_number,
            "status": "failed" if item.error_code is not None else "succeeded",
            "model": identifier(item.model),
            "request_id": identifier(item.request_id),
            "request_attempted": item.request_attempted,
            "elapsed_seconds": item.elapsed_seconds,
            "usage": asdict(item.usage) if item.usage is not None else None,
            "error_code": identifier(item.error_code),
            "http_status": item.http_status,
            "retry_in_seconds": item.retry_in_seconds,
        })

    tools = []
    for item in run.executions:
        path = report_relative_path(item)
        tool = {
            "round_number": item.round_number,
            "tool_name": identifier(item.call.name) if item.call.name in registered_tools else None,
            "call_id": identifier(item.call.id),
            "status": "succeeded" if item.error_code is None else "failed",
            "error_code": identifier(item.error_code),
            "elapsed_seconds": item.elapsed_seconds,
            "report_relative_path": path.as_posix() if path is not None else None,
        }
        if item.result.detail_code in ("sec_timeout", "sec_network", "sec_http"):
            tool["detail_code"] = item.result.detail_code
        tools.append(tool)

    usage = run.usage
    trace = {
        "schema_version": 1,
        "run_id": run.run_id,
        "status": run.status,
        "termination": run.termination,
        "started_at": run.started_at.isoformat(),
        "ended_at": run.ended_at.isoformat(),
        "elapsed_seconds": run.elapsed_seconds,
        "configured_model": identifier(run.configured_model),
        "model_round_count": len(run.rounds),
        "model_request_count": run.model_request_count,
        "tool_call_count": len(run.executions),
        "usage": asdict(usage) if usage is not None else None,
        "requests_with_unknown_usage": run.requests_with_unknown_usage,
        "limits": {
            "model_rounds": run.max_rounds,
            "model_requests": run.max_model_requests,
            "tool_calls": run.max_tool_calls,
            "retries_per_round": MAX_RETRIES_PER_ROUND,
        },
        "model_attempts": attempts,
        "tools": tools,
        "partial_analysis": partial_analysis.name if partial_analysis is not None else None,
    }
    if run.verification is not None:
        trace["verification"] = asdict(run.verification)
    if run.planning is not None:
        trace["planning"] = run.planning
    if run.coverage is not None:
        trace["coverage"] = asdict(run.coverage)
        trace["task_status"] = run.task_status
    return trace


def _write_json(path: Path, value: dict) -> None:
    with NamedTemporaryFile(encoding="utf-8", mode="w", dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            json.dump(value, staged, ensure_ascii=False, allow_nan=False, indent=2)
            staged.write("\n")
            staged.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
