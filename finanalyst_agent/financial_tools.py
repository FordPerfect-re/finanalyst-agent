"""Allowlisted, parameterless financial tools with task-local state."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp
from urllib.error import HTTPError, URLError

from .analysis import FinancialAnalysis, analyze_company, analyze_issuer, analyze_msft
from .edgar import IssuerNotAdapted
from .issuers import MSFT, Issuer
from .llm import ModelResponse, ToolCall, ToolCallingModel, ToolDefinition, ToolRequest, ToolResult


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[str, Callable[[], dict]]] = {}

    def register(self, name: str, description: str, execute: Callable[[], dict]) -> None:
        if name in self._tools:
            raise ValueError("The tool name is already registered.")
        self._tools[name] = (description, execute)

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(
            ToolDefinition(name, description, {"type": "object", "properties": {}, "additionalProperties": False})
            for name, (description, _) in self._tools.items()
        )

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return self._error(call, "unknown_tool", "The requested tool is not registered.")
        try:
            if json.loads(call.arguments) != {}:
                raise ValueError
        except (ValueError, RecursionError):
            return self._error(call, "invalid_arguments", "This tool requires an empty JSON object.")
        try:
            content = json.dumps({"ok": True, "data": tool[1]()}, allow_nan=False, separators=(",", ":"))
        except _ToolError as error:
            return self._error(call, error.code, str(error), detail_code=error.detail_code)
        except Exception:
            # This is the boundary for trusted tool execution, including transport and serialization failures.
            return self._error(call, "execution_failed", "The financial analysis tool failed.")
        return ToolResult(call.id, content)

    @staticmethod
    def _error(call: ToolCall, code: str, message: str, *, detail_code: str | None = None) -> ToolResult:
        return ToolResult(call.id, json.dumps({"ok": False, "error": {"code": code, "message": message}}), code, detail_code)


class _ToolError(Exception):
    def __init__(self, code: str, message: str, *, detail_code: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.detail_code = detail_code


def analysis_tool_name(issuer: Issuer) -> str:
    return f"analyze_{_tool_ticker(issuer)}"


def report_tool_name(issuer: Issuer) -> str:
    return f"export_{_tool_ticker(issuer)}_excel"


def _tool_ticker(issuer: Issuer) -> str:
    return issuer.ticker.lower().replace(".", "_dot_").replace("-", "_dash_")


def create_financial_tools(
    sec_user_agent: str, *, report_root: Path | None = None, issuers: tuple[Issuer, ...] = (MSFT,),
    snapshot_loader: Callable[[Issuer], dict] | None = None,
) -> ToolRegistry:
    """Create one independent analysis and export cache per supported issuer."""
    registry = ToolRegistry()
    for issuer in dict.fromkeys(issuers):
        _register_financial_tools(registry, issuer, sec_user_agent, report_root, snapshot_loader)
    return registry


def _register_financial_tools(registry, issuer, sec_user_agent, report_root, snapshot_loader):
    analysis: FinancialAnalysis | None = None
    snapshot: dict | None = None
    report: Path | None = None

    def analyze() -> dict:
        nonlocal analysis, snapshot
        if snapshot_loader is not None:
            if snapshot is None:
                try:
                    snapshot = snapshot_loader(issuer)
                except (OSError, ValueError, KeyError):
                    raise _ToolError("archive_unavailable", "Archived analysis could not be read.") from None
            return snapshot
        if not sec_user_agent:
            raise _ToolError("sec_configuration", "Configure SEC_USER_AGENT or --sec-user-agent for SEC data.")
        if analysis is None:
            try:
                if issuer == MSFT:
                    analysis = analyze_msft(sec_user_agent)
                elif issuer.year_end is None:
                    analysis = analyze_issuer(issuer, sec_user_agent)
                else:
                    analysis = analyze_company(issuer.ticker, sec_user_agent)
                if issuer != MSFT and analysis.issuer != issuer:
                    analysis = None
                    raise _ToolError("issuer_mismatch", "Financial analysis returned the wrong issuer.")
            except IssuerNotAdapted as error:
                raise _ToolError("execution_failed", str(error), detail_code=error.reason) from None
            except (OSError, EOFError) as error:
                reason = error.reason if isinstance(error, URLError) else error
                detail = ("sec_timeout" if isinstance(reason, TimeoutError) else
                          "sec_http" if isinstance(error, HTTPError) else "sec_network")
                raise _ToolError("execution_failed", "The financial analysis tool failed.", detail_code=detail) from None
        return analysis.to_dict()

    def export() -> dict:
        nonlocal report
        if analysis is None:
            raise _ToolError("analysis_required", f"Run {analysis_tool_name(issuer)} successfully before exporting Excel.")
        if report is None:
            report = _export_report(analysis, report_root)
        return {"path": report.as_posix()}

    as_of = datetime.now(UTC).date().isoformat()
    if issuer != MSFT:
        registry.register(analysis_tool_name(issuer),
                          f"Analyze consolidated {issuer.name} full fiscal years from SEC 10-K filings. No parameters.",
                          analyze)
        if report_root is not None:
            registry.register(report_tool_name(issuer),
                              f"Export the verified-scope {issuer.name} source analysis to Excel. No parameters.",
                              export)
        return
    registry.register(
        "analyze_msft",
        "Use only for a task about Microsoft (MSFT). For a different company, explain the current MSFT-only "
        "scope without calling this tool or substituting Microsoft's data. Retrieve the latest three completed "
        f"Microsoft fiscal years based on filed SEC 10-Ks as of {as_of}. Use the actual fiscal periods, units, "
        "source filings from the result. Show unavailable values only in the table cells whose values are null, "
        "with their reasons, and do not repeat missing-value claims in prose. Label any CAGR with both endpoint "
        "fiscal years. For FCF, compare the change "
        "in operating cash flow with the change in cash CapEx, while reporting net income growth separately. "
        "Net income is an accrual measure and is not cash available for CapEx. Use percentages and ratios "
        "already supplied by the tool. For other changes, give exact differences in USD instead of computing "
        "additional percentages. The facts cannot establish earnings manipulation, the quality of receivables, "
        "or spending on particular projects. Limit explanations to the measured historical periods. "
        "Takes no parameters.",
        analyze,
    )
    if report_root is not None:
        registry.register(
            "export_msft_excel",
            "Save the existing MSFT analysis to an Excel workbook. Use only if the user's task requests Excel "
            "for Microsoft, after analyze_msft succeeds. Takes no parameters. The program chooses the report path.",
            export,
        )


def _export_report(analysis: FinancialAnalysis, report_root: Path) -> Path:
    from .report_generator import export_excel

    root = report_root.absolute()
    if root.resolve() != root:
        raise _ToolError("invalid_report_directory", "The report directory must not contain symbolic links.")
    root.mkdir(parents=True, exist_ok=True)
    ticker = analysis.issuer.ticker
    directory = Path(mkdtemp(dir=root, prefix=f"{ticker.lower()}-"))
    path = directory / f"{ticker}_Financial_Analysis.xlsx"
    try:
        export_excel(analysis, path)
    except Exception:
        directory.rmdir()
        raise
    return path.relative_to(root)


def run_tool_turn(
    model: ToolCallingModel, registry: ToolRegistry, prompt: str,
) -> tuple[ToolRequest, ToolResult, ModelResponse]:
    request = model.request_tool(prompt, registry.definitions())
    result = registry.execute(request.call)
    response = model.finish_tool(prompt, request, result)
    return request, result, response
