"""Run one acceptance case through the production Agent and keep its evidence."""

import argparse
import json
import os
from pathlib import Path
from shutil import copyfile

from finanalyst_agent.agent_loop import run_agent
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.financial_tools import create_financial_tools
from finanalyst_agent.llm import create_text_model
from finanalyst_agent.run_trace import persist_run, report_relative_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("core", "unsupported"))
    scenario = parser.parse_args().scenario
    evidence = Path(__file__).resolve().parent
    report_root = evidence.parent / "agent"
    task_name = "task.txt" if scenario == "core" else "unsupported-task.txt"
    prompt = (evidence / task_name).read_text(encoding="utf-8").rstrip("\n")
    contact = os.getenv("SEC_USER_AGENT", "").strip()
    if not contact:
        parser.error("Set SEC_USER_AGENT before running the acceptance case.")
    model = create_text_model()
    if not isinstance(model, DeepSeekTextModel):
        parser.error("Set LLM_PROVIDER=deepseek.")

    registry = create_financial_tools(contact, report_root=report_root)
    run = run_agent(model, registry, prompt)
    files = persist_run(
        run, report_root.with_name("agent-runs"),
        registered_tools=frozenset(tool.name for tool in registry.definitions()), sec_user_agent=contact,
    )
    directory = evidence / scenario / run.run_id
    directory.mkdir(parents=True, exist_ok=False)
    copyfile(evidence / task_name, directory / "task.txt")
    copyfile(files.trace, directory / "trace.json")
    if run.text is not None:
        (directory / "answer.md").write_text(run.text + "\n", encoding="utf-8")

    for execution in run.executions:
        if execution.error_code is not None:
            continue
        if execution.call.name == "analyze_msft":
            analysis = json.loads(execution.result.content)["data"]
            (directory / "analysis.json").write_text(
                json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
        report = report_relative_path(execution)
        if report is not None:
            copyfile(report_root / report, directory / "MSFT_Financial_Analysis.xlsx")

    summary = {"run_id": run.run_id, "status": run.status, "termination": run.termination, "error": run.error}
    (directory / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**summary, "evidence": str(directory)}, ensure_ascii=False))
    if run.status != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
