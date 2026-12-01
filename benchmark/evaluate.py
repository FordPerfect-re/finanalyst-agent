"""Run or score the versioned FinAnalyst Agent benchmark."""

import argparse
from functools import partial
import hashlib
import io
import json
import math
import os
import platform
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from statistics import median
from unittest.mock import patch
from zipfile import BadZipFile

import openpyxl
from openpyxl.chart import LineChart
from openpyxl.utils.exceptions import InvalidFileException

from finanalyst_agent import deepseek_adapter, edgar, financial_tools
from finanalyst_agent.agent_harness import HARNESSES, get_agent_runner
from finanalyst_agent.run_trace import persist_run, report_relative_path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
TASKS = HERE / "tasks.json"
FIXTURE = HERE / "sec_fy2024_2026.json"
SEC_URLS = {edgar.SUBMISSIONS_URL: "submissions", edgar.COMPANY_FACTS_URL: "company_facts"}
SEC_CONTACT = "FinAnalyst benchmark fixture"
SHEETS = ["Summary", "Income Statement", "Balance Sheet", "Cash Flow", "Financial Metrics", "Sources"]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def write_once(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def response(data):
    stream = io.BytesIO(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    stream.headers = {}
    return stream


class PinnedSEC:
    def __init__(self, fixture, fault):
        self.fixture = fixture
        self.fault = fault
        self.requests = []

    def __call__(self, request, *, timeout):
        endpoint = SEC_URLS.get(request.full_url, "unexpected")
        self.requests.append(endpoint)
        if endpoint == "unexpected" or endpoint == self.fault:
            raise TimeoutError("Injected benchmark SEC transport failure.")
        return response(self.fixture[endpoint])


class ReplayDeepSeek:
    def __init__(self, case):
        self.case = case
        self.step = 0
        self.timeout_pending = case.get("model_timeout", False)

    def __call__(self, request, *, timeout):
        messages = json.loads(request.data)["messages"]
        if request.full_url != deepseek_adapter.CHAT_COMPLETIONS_URL or messages[0]["content"] != self.case["prompt"]:
            raise RuntimeError("Unexpected DeepSeek replay request.")
        if self.timeout_pending:
            self.timeout_pending = False
            raise TimeoutError("Injected benchmark model timeout.")
        tools = self.case["tools"]
        if self.step < len(tools):
            name, _ = tools[self.step]
            call = {"id": f"replay-{self.step}", "type": "function", "function": {"name": name, "arguments": "{}"}}
            choice = {"finish_reason": "tool_calls", "message": {"tool_calls": [call]}}
        else:
            text = self.case.get("replay_answer", self.case.get("exact"))
            if "json" in self.case:
                text = json.dumps(self.case["json"])
            if self.case.get("workbook"):
                tool_reply = json.loads(messages[-1]["content"])
                text = tool_reply.get("data", {}).get("path", "Excel unavailable.")
            choice = {"finish_reason": "stop", "message": {"content": text}}
        self.step += 1
        # There is no provider token usage in a transport replay.
        return response({"model": "benchmark-replay", "choices": [choice]})


def workbook_checks(path):
    missing = dict.fromkeys(("workbook_sheets", "workbook_financial_values", "workbook_charts", "workbook_sources"), False)
    if path is None:
        return missing
    try:
        book = openpyxl.load_workbook(path)
    except (OSError, BadZipFile, InvalidFileException, ValueError, KeyError, SyntaxError):
        return missing
    try:
        if book.sheetnames != SHEETS:
            return missing
        summary = book["Summary"]
        expected = (
            ("FY2024", "FY2025", "FY2026"),
            (245122000000, 281724000000, 331839000000),
            (88136000000, 101832000000, 133749000000),
            (118548000000, 136162000000, 182935000000),
            (74071000000, 71611000000, 66987000000),
        )
        figures = tuple(summary.iter_rows(min_row=7, max_row=11, min_col=2, max_col=4, values_only=True))
        accessions = ("0000950170-24-087843", "0000950170-25-100235", "0001193125-26-323660")
        links = Counter(cell.hyperlink.target for row in book["Sources"] for cell in row if cell.hyperlink)
        return {
            "workbook_sheets": True,
            "workbook_financial_values": figures == expected,
            "workbook_charts": len(summary._charts) == 3 and all(isinstance(chart, LineChart) for chart in summary._charts),
            "workbook_sources": links == Counter({
                edgar.SUBMISSIONS_URL: 1, edgar.COMPANY_FACTS_URL: 1,
                **{edgar.filing_index_url(accession): 15 for accession in accessions},
            }),
        }
    finally:
        book.close()


def answer_matches_json(text, expected):
    try:
        parsed = json.loads(text, object_pairs_hook=_distinct_object)
    except (ValueError, RecursionError):
        return False
    return (type(parsed) is dict and parsed.keys() == expected.keys()
            and all(type(parsed[key]) is type(value) and parsed[key] == value for key, value in expected.items()))


def _distinct_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return result


def run_case(run_agent, model, mode, spec, fixture, case, repetition, destination):
    class BenchmarkDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.combine(date.fromisoformat(spec["as_of"]), datetime.min.time(), tzinfo=tz)

    directory = destination / f'{case["id"]}-{repetition:02d}'
    directory.mkdir()
    report_root = directory / "reports"
    sec = PinnedSEC(fixture, case.get("sec_fault"))
    with ExitStack() as stack:
        stack.enter_context(patch.object(edgar, "urlopen", sec))
        stack.enter_context(patch.object(financial_tools, "datetime", BenchmarkDateTime))
        if mode == "replay":
            stack.enter_context(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "benchmark-fixture-key"}))
            stack.enter_context(patch.object(deepseek_adapter, "urlopen", ReplayDeepSeek(case)))
        registry = financial_tools.create_financial_tools(SEC_CONTACT, report_root=report_root)
        run = run_agent(model, registry, case["prompt"])

    files = persist_run(run, directory / "agent-runs", registered_tools=frozenset(
        tool.name for tool in registry.definitions()
    ), sec_user_agent=SEC_CONTACT)
    trace = read_json(files.trace)
    text = (run.text or "").strip()
    if text:
        (directory / "answer.md").write_text(text + "\n", encoding="utf-8")
    for execution in run.executions:
        if execution.call.name == "analyze_msft" and execution.error_code is None:
            write_json(directory / "analysis.json", json.loads(execution.result.content)["data"])
            break
    reports = sorted(report_root.glob("**/*.xlsx"))
    checks = {
        "completed_with_answer": run.status == "completed" and bool(text),
        "tool_sequence_and_errors": [[item.call.name, item.error_code] for item in run.executions] == case["tools"],
        "sec_sequence": sec.requests == case["sec"],
        "report_count": len(reports) == int(case.get("workbook", False)),
        "model_attempts": (
            [(item.round_number, item.error_code) for item in run.attempts] == [(1, "timeout"), (1, None)]
            if case.get("model_timeout") else all(item.error_code is None for item in run.attempts)
        ),
    }
    if "exact" in case:
        checks["answer"] = text == case["exact"]
    if "json" in case:
        checks["answer"] = answer_matches_json(text, case["json"])
    if case.get("workbook"):
        report = next((path for execution in run.executions if (path := report_relative_path(execution))), None)
        checks["answer_report_path"] = report is not None and text == report.as_posix()
        checks.update(workbook_checks(reports[0] if len(reports) == 1 and report is not None
                                      and reports[0] == report_root / report else None))

    return {
        "case": case["id"], "category": case["category"], "repetition": repetition,
        "run_id": run.run_id, "directory": directory.name, "trace": str(files.trace.relative_to(directory)),
        "checks": checks, "sec_request_count": len(sec.requests), "expected_sec_fault": case.get("sec_fault"),
        "unexpected_model_error_codes": [
            item["error_code"] for item in trace["model_attempts"]
            if item["status"] == "failed" and not (case.get("model_timeout") and item["error_code"] == "timeout")
        ],
        **{key: trace[key] for key in (
            "status", "termination", "elapsed_seconds", "model_round_count", "model_request_count", "tool_call_count",
            "usage", "requests_with_unknown_usage", "configured_model",
        )},
        "response_models": sorted({item["model"] for item in trace["model_attempts"] if item["model"]}),
        **({"verification": trace["verification"]} if "verification" in trace else {}),
    }


def aggregate(rows):
    n = len(rows)
    outcomes = Counter(item["verdict"] for item in rows)
    elapsed = sorted(item["elapsed_seconds"] for item in rows)
    known = [item["usage"] for item in rows if item["usage"] is not None]
    display_pass_rate = outcomes["pass"] / n if not outcomes["pending"] else None
    return {
        "runs": n, "passed": outcomes["pass"], "failed": outcomes["fail"], "pending_review": outcomes["pending"],
        "pass_rate": display_pass_rate,
        "elapsed_seconds": {"p50": median(elapsed), "p95_nearest_rank": elapsed[math.ceil(0.95 * n) - 1]},
        "counts": {key: sum(item[key] for item in rows) for key in (
            "model_round_count", "model_request_count", "tool_call_count", "sec_request_count",
            "requests_with_unknown_usage",
        )},
        "runs_with_reported_usage": len(known),
        "runs_with_complete_usage": sum(
            item["usage"] is not None and item["requests_with_unknown_usage"] == 0 for item in rows
        ),
        "reported_usage_sum": ({key: sum(usage[key] for usage in known) for key in (
            "input_tokens", "output_tokens", "total_tokens",
        )} if known else None),
        "response_models": sorted({model for item in rows for model in item["response_models"]}),
    }


def score(manifest, results, review):
    rubric = {case["id"]: case.get("review", {}) for case in manifest["cases"]}
    expected = {(case_id, repetition) for case_id in rubric for repetition in range(1, manifest["repeats"] + 1)}
    actual = {(item["case"], item["repetition"]) for item in results}
    if actual != expected or len(actual) != len(results):
        raise ValueError("The result matrix is missing runs or contains duplicates.")
    reviewable = {item["run_id"]: rubric[item["case"]] for item in results if rubric[item["case"]]}
    if review.keys() - reviewable.keys():
        raise ValueError("Review contains an unknown or automatically graded run ID.")
    rows = []
    for item in results:
        rules = rubric[item["case"]]
        grades = review.get(item["run_id"], {})
        if (not isinstance(grades, dict) or grades.keys() - rules.keys()
                or any(grade is not None and type(grade) is not bool for grade in grades.values())):
            raise ValueError(f'Invalid review for run {item["run_id"]}.')
        machine_pass = all(item["checks"].values())
        if not machine_pass or False in grades.values():
            verdict = "fail"
        elif any(grades.get(rule) is None for rule in rules):
            verdict = "pending"
        else:
            verdict = "pass"
        rows.append({**item, "review": {rule: grades.get(rule) for rule in rules}, "verdict": verdict})
    return {
        "schema_version": 1,
        "mode": manifest["mode"],
        "overall": aggregate(rows),
        "by_case": {case_id: aggregate([item for item in rows if item["case"] == case_id]) for case_id in rubric},
        "results": rows,
    }


def collect(args, parser):
    if args.repeat < 1:
        parser.error("--repeat must be positive.")
    if args.mode == "live" and not os.getenv("DEEPSEEK_API_KEY", "").strip():
        parser.error("Set DEEPSEEK_API_KEY before choosing live mode.")
    spec = read_json(TASKS)
    fixture = read_json(FIXTURE)
    cases = [case for case in spec["cases"] if args.mode == "replay" or not case.get("replay_only")]
    model = deepseek_adapter.DeepSeekTextModel(model="benchmark-replay" if args.mode == "replay" else None)
    run_agent = get_agent_runner(args.harness)
    if getattr(args, "product_coverage", False):
        if args.harness != "pev-assisted":
            parser.error("--product-coverage requires --harness pev-assisted.")
        run_agent = partial(run_agent, product=True)
    destination = args.directory.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    source_paths = (sorted((PROJECT / "finanalyst_agent").glob("*.py"))
                    + sorted(HERE.glob("*.py")) + [TASKS, FIXTURE, PROJECT / "uv.lock"])
    manifest = {
        "schema_version": 1, "suite_version": spec["version"], "as_of": spec["as_of"],
        "started_at_utc": datetime.now(UTC).isoformat(), "mode": args.mode,
        "harness": args.harness,
        "configured_model": model.model, "model_timeout_seconds": model.timeout, "repeats": args.repeat,
        "python": platform.python_version(), "platform": platform.platform(), "openpyxl": openpyxl.__version__,
        "sha256": {str(path.relative_to(PROJECT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths},
        "cases": [{key: value for key, value in case.items() if key != "replay_answer"} for case in cases],
    }
    if args.harness in ("langgraph", "pev", "pev-assisted"):
        manifest["langgraph_version"] = version("langgraph")
    if getattr(args, "product_coverage", False):
        manifest["product_coverage"] = True
    write_json(destination / "manifest.json", manifest)
    results = []
    review = {}
    for repetition in range(1, args.repeat + 1):
        for case in cases:
            item = run_case(run_agent, model, args.mode, spec, fixture, case, repetition, destination)
            results.append(item)
            if rules := case.get("review"):
                review[item["run_id"]] = dict.fromkeys(rules)
            print(f'{item["directory"]} {item["run_id"]} {item["termination"]}', flush=True)
    write_json(destination / "results.json", results)
    write_json(destination / "review.json", review)
    return destination, score(manifest, results, review)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Collect run evidence and an initial score.")
    run.add_argument("directory", type=Path, help="Create this new evidence directory.")
    run.add_argument("--mode", required=True, choices=("replay", "live"))
    run.add_argument("--harness", choices=HARNESSES, default="baseline")
    run.add_argument("--product-coverage", action="store_true", help="Replay the coverage-verified product path.")
    run.add_argument("--repeat", type=int, default=1)
    report = commands.add_parser("score", help="Rescore existing evidence with review.json, offline.")
    report.add_argument("directory", type=Path)
    try:
        args = parser.parse_args()
        if args.command == "run":
            directory, summary = collect(args, parser)
            write_once(directory / "summary.json", summary)
        else:
            directory = args.directory
            summary = score(read_json(directory / "manifest.json"), read_json(directory / "results.json"),
                            read_json(directory / "review.json"))
            write_json(directory / "summary.json", summary)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Benchmark input or evidence error: {error}\n")
    print(json.dumps(summary["overall"], ensure_ascii=False, indent=2))
    if summary["overall"]["failed"]:
        raise SystemExit(1)
    if summary["overall"]["pending_review"]:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
