"""Score the frozen development or holdout partition of generalization v2."""

import argparse
import hashlib
import os
from pathlib import Path
from subprocess import check_output
from unittest.mock import patch

from benchmark.evaluate import FIXTURE, PinnedSEC, aggregate, read_json, write_json
from finanalyst_agent import edgar, financial_tools
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.pev_harness import run_assisted_pev_agent
from finanalyst_agent.run_trace import persist_run, report_relative_path

CASES = Path(__file__).with_name("generalization_v2.json")


def checks_for(case, run, report, sec):
    state = run.planning or {}
    plan = state.get("plan", {})
    route = case["route"]
    decision = case.get("decision", "chat" if route == "chat" else "execute")
    text = run.text or ""
    checks = {
        "route": state.get("route") == route,
        "decision": state.get("decision") == decision,
        "finished": run.status == "completed" and bool(text.strip()),
        "model_path": (run.model_request_count > 0) == (route in ("chat", "assisted")),
        "planning_context": (0 < state.get("input_bytes", 0) < 8000) if route == "assisted" else state.get("input_bytes") == 0,
    }
    if decision == "execute":
        checks.update(
            verified=run.verification.status == "verified",
            metrics=set(case["metrics"]) <= set(plan.get("metrics", ())),
            years=list(plan.get("fiscal_years", ())) == case["years"],
            delivery=plan.get("delivery") == case.get("delivery", "answer"),
            tools=[(item.call.name, item.error_code) for item in run.executions]
                  == ([("analyze_msft", None), ("export_msft_excel", None)] if case.get("delivery") == "excel"
                      else [("analyze_msft", None)]),
            sec=sec.requests == ["submissions", "company_facts"],
        )
        if "unit" in case:
            checks["unit"] = plan.get("money_unit") == case["unit"]
        if case.get("reconcile"):
            checks["reconcile"] = plan.get("reconcile") is True and "自由现金流等于经营现金流减现金资本支出" in text
        if case.get("missing"):
            checks["missing"] = "缺少期初股东权益余额" in text and "FY2023" in text and text.count("无法计算") == 2
        if case.get("delivery") == "excel":
            checks["workbook"] = report is not None and report.is_file() and "Excel" in text and "SEC 10-K" in text
    else:
        checks["no_tools"] = not run.executions and not sec.requests
        if decision in ("clarify", "unsupported"):
            checks["limit_disclosed"] = "支持" in text and ("请明确" in text or "无法" in text or "超出" in text)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--split", choices=("development", "holdout"), required=True)
    args = parser.parse_args()
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        parser.error("Set DEEPSEEK_API_KEY.")
    root = args.directory.resolve()
    root.mkdir(parents=True)
    model = DeepSeekTextModel()
    spec, fixture = read_json(CASES), read_json(FIXTURE)
    sources = (sorted(Path("finanalyst_agent").glob("*.py"))
               + [CASES, CASES.with_suffix(".md"), Path(__file__), FIXTURE, Path("uv.lock")])
    write_json(root / "manifest.json", {
        "suite_version": 2, "split": args.split, "configured_model": model.model,
        "git_head": check_output(("git", "rev-parse", "HEAD"), text=True).strip(),
        "sha256": {path.name if path.is_absolute() else str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
    })
    results = []
    for case in (case for case in spec["cases"] if case["split"] == args.split):
        directory = root / case["id"]
        directory.mkdir()
        report_root = directory / "reports"
        sec = PinnedSEC(fixture, None)
        contact = "v2 fixture contact"
        registry = financial_tools.create_financial_tools(contact, report_root=report_root)
        with patch.object(edgar, "urlopen", sec):
            run = run_assisted_pev_agent(model, registry, case["prompt"])
        files = persist_run(run, directory / "runs", registered_tools=frozenset(x.name for x in registry.definitions()),
                            sec_user_agent=contact)
        trace = read_json(files.trace)
        if run.text:
            (directory / "answer.md").write_text(run.text + "\n", encoding="utf-8")
        report = next((p for item in run.executions if (p := report_relative_path(item))), None)
        checks = checks_for(case, run, report_root / report if report else None, sec)
        item = {
            "case": case["id"], "verdict": "pass" if all(checks.values()) else "fail", "checks": checks,
            "trace": str(files.trace.relative_to(root)), "sec_request_count": len(sec.requests),
            **{key: trace[key] for key in ("planning", "status", "termination", "elapsed_seconds", "model_round_count",
                                           "model_request_count", "tool_call_count", "usage", "requests_with_unknown_usage")},
            "response_models": sorted({a["model"] for a in trace["model_attempts"] if a["model"]}),
        }
        write_json(directory / "result.json", item)
        results.append(item)
        print(case["id"], item["verdict"], [key for key, ok in checks.items() if not ok], flush=True)
    summary = aggregate(results)
    summary["planning_input_bytes"] = sum(item["planning"]["input_bytes"] for item in results)
    write_json(root / "summary.json", {"overall": summary, "results": results})
    if summary["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
