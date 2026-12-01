"""Local SQLite recovery for the deterministic PEV financial path."""

import fcntl
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langsmith import tracing_context

from .agent_loop import AgentResult, ToolExecution, VerificationRecord, _RunState, _Stop, _new_run_state
from .finance_verification import Claim, Evidence
from .financial_tools import create_financial_tools
from .issuers import Issuer
from .llm import ToolCall, ToolResult
from .pev_harness import _BUILDER, _Context
from .report_generator import export_excel_payload
from .research_plan import ResearchPlan, plan_research
from .run_trace import persist_run, report_relative_path


PAUSE_AFTER = {"analysis": "executor", "verification": "verification", "report": "delivery"}
_DB_VERSION = 1
_TOOLS = {"plan-analysis": "analyze_msft", "plan-report": "export_msft_excel"}
_ALLOWED_TYPES = (_RunState, _Stop, AgentResult, VerificationRecord, ToolExecution, ToolCall, ToolResult,
                  ResearchPlan, Claim, Evidence, Issuer)


class RecoveryError(Exception):
    pass


class _NoModel:
    def next_turn(self, *args):
        raise RecoveryError("Checkpoint mode supports deterministic financial tasks only.")


def _private_dir(path: Path, *, create: bool = False) -> None:
    if path.resolve() != path:
        raise RecoveryError("Checkpoint paths must not contain symbolic links.")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.is_dir():
        raise RecoveryError("Checkpoint directory or task is missing.")
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RecoveryError("Checkpoint directory must be private to the current user (0700).")


@contextmanager
def _task_db(directory: Path, *, new: bool):
    _private_dir(directory, create=new)
    lock_file = directory / "task.lock"
    with os.fdopen(os.open(lock_file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RecoveryError("This task is already in use by another process.") from None
        path = directory / "state.sqlite3"
        if new:
            path.touch(mode=0o600, exist_ok=False)
        if path.is_symlink() or not path.is_file():
            raise RecoveryError("SQLite checkpoint is missing or invalid.")
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RecoveryError("SQLite checkpoint must be private to the current user (0600).")
        if not new:
            with path.open("rb") as stream:
                if stream.read(16) != b"SQLite format 3\x00":
                    raise RecoveryError("SQLite checkpoint failed its file integrity check.")
        with closing(sqlite3.connect(path, check_same_thread=False)) as journal, closing(
            sqlite3.connect(path, check_same_thread=False)
        ) as graph_db:
            if new:
                with journal:
                    journal.execute("CREATE TABLE tool_journal (call_id TEXT PRIMARY KEY, result TEXT, report_hash TEXT)")
                    journal.execute(f"PRAGMA user_version={_DB_VERSION}")
            if journal.execute("PRAGMA user_version").fetchone()[0] != _DB_VERSION:
                raise RecoveryError("Incompatible SQLite checkpoint version.")
            yield journal, graph_db


class _DurableTools:
    def __init__(self, journal: sqlite3.Connection, directory: Path, sec_user_agent: str):
        self.journal = journal
        self.analysis = create_financial_tools(sec_user_agent)
        self.report_root = directory / "reports"
        self.relative_report = Path(f"msft-{directory.name}") / "MSFT_Financial_Analysis.xlsx"
        self.report = self.report_root / self.relative_report

    def execute(self, call: ToolCall) -> ToolResult:
        if _TOOLS.get(call.id) != call.name or call.arguments != "{}":
            raise RecoveryError("Invalid checkpoint tool call.")
        row = self.journal.execute(
            "SELECT result, report_hash FROM tool_journal WHERE call_id=?", (call.id,),
        ).fetchone()
        if row is not None and row[0] is not None:
            result = ToolResult(**json.loads(row[0]))
            if result.call_id != call.id:
                raise RecoveryError("Invalid checkpoint tool result.")
            if call.id == "plan-report" and result.error is None:
                self.validate_report(row[1])
            return result
        report_hash = None
        if row is not None:
            # The prior process may have finished the atomic rename before it recorded the outcome.
            if call.id == "plan-report" and self.report.exists():
                report_hash = self.validate_report()
                result = self._report_result(call)
            else:
                result = self._failure(call, "interrupted_tool")
        else:
            with self.journal:
                self.journal.execute("INSERT INTO tool_journal (call_id) VALUES (?)", (call.id,))
            if call.id == "plan-analysis":
                result = self.analysis.execute(call)
            else:
                result, report_hash = self._export(call)
        self._record(result, report_hash)
        return result

    def _record(self, result: ToolResult, report_hash: str | None) -> None:
        record = {field: getattr(result, field) for field in ("call_id", "content", "error", "detail_code")}
        with self.journal:
            self.journal.execute(
                "UPDATE tool_journal SET result=?, report_hash=? WHERE call_id=?",
                (json.dumps(record, allow_nan=False), report_hash, result.call_id),
            )

    def _export(self, call: ToolCall) -> tuple[ToolResult, str | None]:
        row = self.journal.execute("SELECT result FROM tool_journal WHERE call_id='plan-analysis'").fetchone()
        if not row or not row[0] or self.report.exists() or self.report.resolve() != self.report:
            raise RecoveryError("Missing analysis or unexpected report at the checkpoint path.")
        payload = json.loads(json.loads(row[0])["content"])["data"]
        try:
            export_excel_payload(payload, self.report)
        except (OSError, ValueError):
            return self._failure(call, "execution_failed"), None
        return self._report_result(call), self.validate_report()

    def _report_result(self, call: ToolCall) -> ToolResult:
        return ToolResult(call.id, json.dumps({"ok": True, "data": {"path": self.relative_report.as_posix()}}))

    @staticmethod
    def _failure(call: ToolCall, code: str) -> ToolResult:
        return ToolResult(call.id, json.dumps({"ok": False, "error": {"code": code}}), code)

    def validate_report(self, expected_hash: str | None = None) -> str:
        if self.report.resolve() != self.report or not self.report.is_file():
            raise RecoveryError("The checkpoint report is missing or invalid.")
        try:
            with ZipFile(self.report) as workbook:
                if "xl/workbook.xml" not in workbook.namelist() or workbook.testzip() is not None:
                    raise RecoveryError("The checkpoint report is corrupt.")
            with self.report.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except (OSError, BadZipFile):
            raise RecoveryError("The checkpoint report is unreadable.") from None
        if expected_hash is not None and digest != expected_hash:
            raise RecoveryError("The checkpoint report has changed.")
        return digest


def checkpoint_task(
    root: Path, *, prompt: str | None = None, task_id: str | None = None, sec_user_agent: str = "",
    pause_after: str | None = None, inspect: bool = False, tool_budget: int | None = None, on_start=None,
) -> dict:
    new = prompt is not None
    if new == (task_id is not None) or (new and inspect) or (not new and tool_budget is not None):
        raise RecoveryError("Choose start, resume, or inspect. Budgets are set only on start.")
    if pause_after is not None and pause_after not in PAUSE_AFTER:
        raise RecoveryError("Invalid checkpoint pause stage.")
    if new:
        plan = plan_research(prompt)
        if plan.task_type not in ("query", "research", "report"):
            raise RecoveryError("Checkpoint mode supports planned MSFT financial tasks only.")
        run = _new_run_state(_NoModel(), 5, 4 if tool_budget is None else tool_budget, None)
        task_id = run.run_id
    if not re.fullmatch(r"[a-f0-9]{32}", task_id or ""):
        raise RecoveryError("Invalid checkpoint task ID.")
    root = root.absolute()
    directory = root / task_id
    _private_dir(root, create=new)
    try:
        with _task_db(directory, new=new) as (journal, graph_db), tracing_context(enabled=False, parent=False):
            serde = JsonPlusSerializer(allowed_msgpack_modules=tuple((cls.__module__, cls.__name__) for cls in _ALLOWED_TYPES))
            graph = _BUILDER.compile(checkpointer=SqliteSaver(graph_db, serde=serde))
            config = {"configurable": {"thread_id": task_id}, "recursion_limit": 10}
            registry = _DurableTools(journal, directory, sec_user_agent)
            if not new:
                state = graph.get_state(config)
                if not state.values:
                    raise RecoveryError("No saved LangGraph checkpoint for this task.")
                if not isinstance(state.values.get("run"), _RunState) or state.values["run"].run_id != task_id:
                    raise RecoveryError("Invalid LangGraph checkpoint state.")
                if state.next and not inspect:
                    graph.invoke(None, config, context=_Context(_NoModel(), registry, ""),
                                 durability="sync", interrupt_after=[PAUSE_AFTER[pause_after]] if pause_after else ())
            else:
                if on_start is not None:
                    on_start(task_id)
                graph.invoke({"run": run, "plan": plan}, config, context=_Context(_NoModel(), registry, ""),
                             durability="sync", interrupt_after=[PAUSE_AFTER[pause_after]] if pause_after else ())
            state = graph.get_state(config)
            return _describe(state, registry, directory, task_id, sec_user_agent, inspect)
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, AttributeError):
        raise RecoveryError("Checkpoint could not be read or saved. Check its integrity and permissions.") from None


def _describe(state, registry: _DurableTools, directory: Path, task_id: str, contact: str, inspect: bool) -> dict:
    run = state.values["run"]
    attempts = registry.journal.execute("SELECT count(*) FROM tool_journal").fetchone()[0]
    result = state.values.get("result")
    output = {"task_id": task_id, "status": "paused", "next": list(state.next),
              "model_request_count": sum(attempt.request_attempted for attempt in run.attempts),
              "tool_call_count": attempts, "max_tool_calls": run.max_tool_calls,
              "max_model_requests": run.max_model_requests, "max_rounds": run.max_rounds}
    if state.next:
        return output
    if not isinstance(result, AgentResult):
        raise RecoveryError("The checkpoint has no resumable state or final result.")
    result = replace(result, elapsed_seconds=max(0.0, (result.ended_at - result.started_at).total_seconds()))
    output.update(status=result.status, termination=result.termination, text=result.text, error=result.error,
                  verification=asdict(result.verification) if result.verification is not None else None,
                  usage=asdict(result.usage) if result.usage is not None else None)
    if any(report_relative_path(execution) for execution in result.executions):
        row = registry.journal.execute("SELECT report_hash FROM tool_journal WHERE call_id='plan-report'").fetchone()
        if not row or row[0] is None:
            raise RecoveryError("The checkpoint report has no recorded checksum.")
        registry.validate_report(row[0])
        output["report_path"] = str(registry.report)
    if not inspect:
        files = persist_run(result, directory / "traces", registered_tools=frozenset(_TOOLS.values()),
                            sec_user_agent=contact, resume=True)
        output["trace_path"] = str(files.trace)
        if files.partial_analysis is not None:
            output["partial_analysis_path"] = str(files.partial_analysis)
    return output
