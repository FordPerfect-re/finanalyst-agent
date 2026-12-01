"""Collect the four current Harnesses on the frozen v1 and v2 suites."""

import argparse
import hashlib
import json
import os
import platform
from dataclasses import replace
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from subprocess import check_output
from unittest.mock import patch

from benchmark import evaluate, generalization
from finanalyst_agent import assisted_planner, edgar, financial_tools
from finanalyst_agent.agent_harness import HARNESSES, get_agent_runner
from finanalyst_agent.agent_loop import DEFAULT_MAX_ROUNDS, DEFAULT_MAX_TOOL_CALLS, VerificationRecord
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.run_trace import persist_run, report_relative_path

MODEL = "deepseek-flash"
REQUEST_LIMIT = 150
TOKEN_STOP = 650_000


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.combine(date(2026, 11, 28), datetime.min.time(), tzinfo=tz)


def run_v2(runner, model, fixture, case, root):
    directory = root / case["id"]
    directory.mkdir()
    report_root = directory / "reports"
    sec = evaluate.PinnedSEC(fixture, None)
    registry = financial_tools.create_financial_tools(evaluate.SEC_CONTACT, report_root=report_root)
    with patch.object(edgar, "urlopen", sec), patch.object(financial_tools, "datetime", FixedDateTime):
        run = runner(model, registry, case["prompt"])
    files = persist_run(run, directory / "runs", registered_tools=frozenset(x.name for x in registry.definitions()),
                        sec_user_agent=evaluate.SEC_CONTACT)
    trace = evaluate.read_json(files.trace)
    if run.text:
        (directory / "answer.md").write_text(run.text + "\n", encoding="utf-8")
    for execution in run.executions:
        if execution.call.name == "analyze_msft" and execution.error_code is None:
            evaluate.write_json(directory / "analysis.json", json.loads(execution.result.content)["data"])
            break
    report = next((p for item in run.executions if (p := report_relative_path(item))), None)
    report_file = report_root / report if report else None
    # The frozen scorer was written for Assisted PEV, where a verification record always exists.
    graded_run = run if run.verification is not None else replace(
        run, verification=VerificationRecord("unavailable", 0, 0, ()))
    frozen = generalization.checks_for(case, graded_run, report_file, sec)
    executed = [(item.call.name, item.error_code) for item in run.executions]
    expects_finance = case.get("decision", "chat" if case["route"] == "chat" else "execute") == "execute"
    expects_report = case.get("delivery") == "excel"
    expected_tools = [("analyze_msft", None)] if expects_finance else []
    if expects_report:
        expected_tools.append(("export_msft_excel", None))
    workbooks = list(report_root.glob("**/*.xlsx"))
    common = {
        "finished": run.status == "completed" and bool((run.text or "").strip()),
        "tool_sequence": executed == expected_tools,
        "sec_sequence": sec.requests == (["submissions", "company_facts"] if expects_finance else []),
        "delivery": (workbooks == [report_file] and all(evaluate.workbook_checks(report_file).values()))
                    if expects_report else not workbooks,
    }
    return {
        "case": case["id"], "split": case["split"], "frozen_checks": frozen, "common_checks": common,
        "tools": executed, "sec_endpoints": sec.requests, "sec_request_count": len(sec.requests),
        "trace": str(files.trace.relative_to(root)), "planning": trace.get("planning"),
        "verification": trace.get("verification"),
        "unexpected_model_error_codes": [a["error_code"] for a in trace["model_attempts"] if a["error_code"]],
        "response_models": sorted({a["model"] for a in trace["model_attempts"] if a["model"]}),
        **{key: trace[key] for key in ("status", "termination", "elapsed_seconds", "model_round_count",
                                      "model_request_count", "tool_call_count", "usage", "requests_with_unknown_usage")},
    }


def collect(root):
    root.mkdir(parents=True, exist_ok=False)
    model = DeepSeekTextModel(model=MODEL)
    v1 = evaluate.read_json(evaluate.TASKS)
    v2 = evaluate.read_json(generalization.CASES)
    fixture = evaluate.read_json(evaluate.FIXTURE)
    eligible = [case for case in v1["cases"] if not case.get("replay_only")]
    files = (list(Path("finanalyst_agent").glob("*.py")) + list(Path("benchmark").glob("*.py"))
             + [evaluate.TASKS, evaluate.FIXTURE, generalization.CASES, generalization.CASES.with_suffix(".md"),
                Path("uv.lock")])
    manifest = {
        "started_at_utc": datetime.now(UTC).isoformat(),
        "git_head": check_output(("git", "rev-parse", "HEAD"), text=True).strip(),
        "python": platform.python_version(), "platform": platform.platform(),
        "versions": {name: version(name) for name in ("langgraph", "langgraph-checkpoint-sqlite", "openpyxl")},
        "model": model.model, "timeout_seconds": model.timeout, "as_of": v1["as_of"],
        "harnesses": HARNESSES, "repeat": 1,
        "model_settings": {"agent": ["enabled", "low", 8192], "planner": ["disabled", None, 512]},
        "budgets": {"rounds_per_task": DEFAULT_MAX_ROUNDS, "requests_per_task": DEFAULT_MAX_ROUNDS,
                    "tools_per_task": DEFAULT_MAX_TOOL_CALLS, "request_limit": REQUEST_LIMIT, "token_stop": TOKEN_STOP},
        "sec": "fixed responses; v1 SEC failure injected",
        "sha256": {str(path.resolve().relative_to(Path.cwd())): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted(files)},
        "excluded_from_live": [case["id"] for case in v1["cases"] if case.get("replay_only")],
    }
    evaluate.write_once(root / "manifest.json", manifest)
    runners = {name: get_agent_runner(name) for name in HARNESSES}
    requests = tokens = 0
    with patch.object(assisted_planner, "datetime", FixedDateTime):
        for suite, cases in (("v1", eligible), ("v2", v2["cases"])):
            for name in runners:
                destination = root / suite / name
                destination.mkdir(parents=True)
                if suite == "v1":
                    evaluate.write_once(destination / "manifest.json", {
                        "mode": "live", "repeats": 1, "cases": eligible, "harness": name,
                        "suite_version": v1["version"],
                    })
            for index, case in enumerate(cases):
                offset = index % len(HARNESSES)
                for name in HARNESSES[offset:] + HARNESSES[:offset]:
                    if requests + DEFAULT_MAX_ROUNDS > REQUEST_LIMIT or tokens >= TOKEN_STOP:
                        raise SystemExit(f"Stopped at budget: {requests} requests, {tokens} reported tokens.")
                    destination = root / suite / name
                    if suite == "v1":
                        item = evaluate.run_case(runners[name], model, "live", v1, fixture, case, 1, destination)
                        result_file = destination / item["directory"] / "result.json"
                    else:
                        item = run_v2(runners[name], model, fixture, case, destination)
                        result_file = destination / case["id"] / "result.json"
                    evaluate.write_once(result_file, item)
                    requests += item["model_request_count"]
                    tokens += (item["usage"] or {}).get("total_tokens", 0)
                    print(suite, case["id"], name, item["termination"], requests, tokens, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        parser.error("Set DEEPSEEK_API_KEY.")
    collect(args.directory.resolve())


if __name__ == "__main__":
    main()
