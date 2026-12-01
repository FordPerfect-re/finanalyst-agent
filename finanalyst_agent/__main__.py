"""Command-line entry point for FinAnalyst Agent."""

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from .agent_harness import HARNESSES
from .research import DEFAULT_HARNESS, run_research
from .analysis import analyze_msft
from .edgar import (
    BALANCE_SHEET_TAGS,
    CASH_FLOW_TAGS,
    COMPANY_FACTS_URL,
    INCOME_STATEMENT_TAGS,
    REVENUE_TAG,
    REVENUE_UNIT,
    fetch_msft_annual_balance_sheet,
    fetch_msft_annual_cash_flow,
    fetch_msft_annual_filings,
    fetch_msft_annual_income_statement,
    fetch_msft_annual_revenue,
    filing_index_url,
)


AGENT_REPORT_ROOT = Path(__file__).resolve().parent.parent / "outputs" / "agent"


def _run_agent_cli(parser: argparse.ArgumentParser, prompt: str, sec_user_agent: str, harness: str,
                   report_formats: tuple[str, ...] = (), report_root: Path | None = None, *,
                   archived: bool = False) -> None:
    from .run_trace import persist_run, report_relative_path

    if not prompt.strip():
        parser.error("--llm-agent-prompt requires non-blank text")
    root = report_root or AGENT_REPORT_ROOT
    root = root.resolve()
    result = run_research(prompt, sec_user_agent=sec_user_agent, report_root=root, harness=harness,
                          report_formats=report_formats, archived=archived)
    run = result.run

    tools = []
    for execution in run.executions:
        call = execution.call
        tool = {"id": call.id, "name": call.name, "error": execution.error_code}
        if execution.result.detail_code == "sec_timeout":
            tool["detail_code"] = execution.result.detail_code
        relative_path = report_relative_path(execution)
        if relative_path is not None and root / relative_path in result.reports:
            tool["report_path"] = str(root / relative_path)
        tools.append(tool)

    files = None
    trace_error = None
    try:
        files = persist_run(
            run, (root / "runs" if report_root is not None else root.with_name("agent-runs")),
            registered_tools=result.registered_tools, sec_user_agent=sec_user_agent,
        )
    except (OSError, ValueError):
        trace_error = "Could not save the Agent run trace or partial analysis."

    output = {
        "run_id": run.run_id,
        "status": result.status,
        "harness": result.harness,
        "coverage": asdict(run.coverage) if run.coverage is not None else None,
        "termination": run.termination,
        "text": run.text,
        "rounds": [asdict(item) for item in run.rounds],
        "usage": asdict(run.usage) if run.usage is not None else None,
        "requests_with_unknown_usage": run.requests_with_unknown_usage,
        "model_request_count": run.model_request_count,
        "tool_call_count": len(run.executions),
        "tools": tools,
        "error": run.error,
        "trace_path": str(files.trace) if files is not None else None,
        "partial_analysis_path": str(files.partial_analysis) if files and files.partial_analysis else None,
        "trace_error": trace_error,
    }
    if run.verification is not None:
        output["verification"] = asdict(run.verification)
    if run.planning is not None:
        output["planning"] = run.planning
    if result.bundle is not None:
        output["report_bundle"] = {
            "schema_version": result.bundle.schema_version,
            "artifacts": [{**asdict(artifact), "path": str(artifact.path)} for artifact in result.bundle.artifacts],
            "missing_formats": result.bundle.missing_formats,
        }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if result.status != "completed" or trace_error is not None:
        parser.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="finanalyst-agent",
        description="Research supported SEC issuers, export an Excel analysis, or call a text model.",
    )
    parser.add_argument(
        "--sec-user-agent",
        metavar="NAME_AND_EMAIL",
        help="Fetch recent MSFT 10-K filings using your name and contact email.",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--revenue",
        action="store_true",
        help="Fetch consolidated revenue for the latest three completed MSFT fiscal years.",
    )
    modes.add_argument(
        "--income-statement",
        action="store_true",
        help="Fetch five consolidated income statement amounts for the latest three MSFT fiscal years.",
    )
    modes.add_argument(
        "--balance-sheet",
        action="store_true",
        help="Fetch six consolidated balance sheet amounts at the latest three MSFT fiscal year ends.",
    )
    modes.add_argument(
        "--cash-flow",
        action="store_true",
        help="Fetch signed net cash flows and cash capital expenditures for three MSFT fiscal years.",
    )
    modes.add_argument(
        "--analyze",
        action="store_true",
        help="Fetch and validate all three annual MSFT statements and output financial analysis as JSON.",
    )
    modes.add_argument(
        "--export-excel",
        action="store_true",
        help="Fetch and analyze the latest three completed MSFT fiscal years and export an Excel workbook.",
    )
    modes.add_argument(
        "--llm-prompt",
        metavar="TEXT",
        help="Generate text via LLM_PROVIDER (openai or deepseek) and print the response as JSON.",
    )
    modes.add_argument(
        "--llm-tool-prompt",
        metavar="TEXT",
        help="Run one DeepSeek tool call against the MSFT analysis and print the final response as JSON.",
    )
    modes.add_argument(
        "--llm-agent-prompt",
        metavar="TEXT",
        help="Run a bounded financial research task with optional HTML or Excel reports.",
    )
    modes.add_argument("--resume-task", metavar="ID", help="Continue a saved PEV task (macOS/Linux).")
    modes.add_argument("--checkpoint-status", metavar="ID", help="Inspect a saved PEV task (macOS/Linux).")
    parser.add_argument("--checkpoint-dir", type=Path, help="Use a private SQLite checkpoint directory for PEV (macOS/Linux).")
    parser.add_argument("--pause-after", choices=("analysis", "verification", "report"), help="Pause after saving a checkpoint.")
    parser.add_argument("--checkpoint-tool-budget", type=int, help="Override the tool budget when starting a saved PEV task.")
    parser.add_argument(
        "--agent-harness",
        choices=HARNESSES,
        help=f"Orchestration for --llm-agent-prompt (default: {DEFAULT_HARNESS}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        metavar="PATH",
        help="Excel path for --export-excel (default: msft-financial-analysis.xlsx).",
    )
    parser.add_argument("--report-format", choices=("html", "excel"), action="append", default=[],
                        help="Create a research bundle in the requested format. Can be repeated. Includes JSON.")
    parser.add_argument("--report-dir", type=Path, help="Root directory for task reports and the run trace.")
    parser.add_argument("--archived", action="store_true", help="Use the fixed offline SEC snapshots for a research bundle.")
    args = parser.parse_args()

    if args.output is not None and not args.export_excel:
        parser.error("--output requires --export-excel")
    saved_task = args.resume_task or args.checkpoint_status
    if args.archived and not args.report_format:
        parser.error("--archived requires --report-format html or excel.")
    if args.report_format or args.report_dir is not None:
        if args.llm_agent_prompt is None or args.checkpoint_dir is not None or saved_task:
            parser.error("Research report options require a non-checkpoint --llm-agent-prompt.")
        if args.report_format and args.agent_harness not in (None, DEFAULT_HARNESS):
            parser.error("--report-format requires the product harness.")
    if args.checkpoint_dir is not None or saved_task:
        if not saved_task and (args.llm_agent_prompt is None or args.agent_harness != "pev"):
            parser.error("New checkpoints require --agent-harness pev and --llm-agent-prompt.")
        if args.agent_harness not in (None, "pev"):
            parser.error("Checkpoint mode requires PEV.")
        if args.checkpoint_status and args.pause_after:
            parser.error("--pause-after requires start or resume.")
        if sys.platform == "win32":
            parser.exit(1, "Checkpoint error: PEV checkpoints require macOS or Linux.\n")
        from .checkpoint import RecoveryError, checkpoint_task

        try:
            info = checkpoint_task(
                args.checkpoint_dir or Path(".finanalyst-checkpoints"), prompt=args.llm_agent_prompt,
                task_id=saved_task, pause_after=args.pause_after, inspect=args.checkpoint_status is not None,
                sec_user_agent=(args.sec_user_agent or os.getenv("SEC_USER_AGENT", "")).strip(),
                tool_budget=args.checkpoint_tool_budget,
                on_start=lambda task_id: print(f"Checkpoint task ID: {task_id}", file=sys.stderr, flush=True),
            )
        except (RecoveryError, OSError, ValueError) as error:
            parser.exit(1, f"Checkpoint error: {error}\n")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        if not args.checkpoint_status and info["status"] not in ("completed", "paused"):
            parser.exit(1)
        return
    if args.pause_after is not None or args.checkpoint_tool_budget is not None:
        parser.error("Checkpoint options require --checkpoint-dir or --resume-task.")
    if args.agent_harness is not None and args.llm_agent_prompt is None:
        parser.error("--agent-harness requires --llm-agent-prompt")
    if args.llm_agent_prompt is not None:
        sec_user_agent = "" if args.archived else (args.sec_user_agent or os.getenv("SEC_USER_AGENT", "")).strip()
        _run_agent_cli(parser, args.llm_agent_prompt, sec_user_agent, args.agent_harness or DEFAULT_HARNESS,
                       tuple(args.report_format), args.report_dir, archived=args.archived)
        return
    if args.llm_prompt is not None or args.llm_tool_prompt is not None:
        tool_mode = args.llm_tool_prompt is not None
        mode = "--llm-tool-prompt" if tool_mode else "--llm-prompt"
        prompt = args.llm_tool_prompt if tool_mode else args.llm_prompt
        if not tool_mode and args.sec_user_agent is not None:
            parser.error("--llm-prompt cannot be used with --sec-user-agent")
        if not prompt.strip():
            parser.error(f"{mode} requires non-blank text")
        sec_user_agent = (args.sec_user_agent or os.getenv("SEC_USER_AGENT", "")).strip() if tool_mode else ""
        if tool_mode and not sec_user_agent:
            parser.error("--llm-tool-prompt requires --sec-user-agent or SEC_USER_AGENT")
        from .llm import LLMError, create_text_model

        try:
            config = create_text_model()
            if tool_mode:
                from .deepseek_adapter import DeepSeekTextModel
                from .financial_tools import create_financial_tools, run_tool_turn

                if not isinstance(config, DeepSeekTextModel):
                    raise LLMError("configuration", "--llm-tool-prompt requires LLM_PROVIDER=deepseek.")
                request, result, response = run_tool_turn(config, create_financial_tools(sec_user_agent), prompt)
            else:
                response = config.generate(prompt)
        except LLMError as error:
            details = [error.kind]
            if error.http_status is not None:
                details.append(f"HTTP {error.http_status}")
            if error.request_id:
                details.append(f"request ID {error.request_id}")
            if error.usage is not None:
                details.append(f"usage {json.dumps(asdict(error.usage))}")
            parser.exit(1, f"LLM call failed ({', '.join(details)}). {error}\n")
        if tool_mode:
            output = {"tool_request": asdict(request), "tool_error": result.error, "response": asdict(response)}
            print(json.dumps(output, ensure_ascii=False, indent=2))
            if result.error is not None:
                parser.exit(1)
        else:
            print(json.dumps(asdict(response), ensure_ascii=False, indent=2))
        return

    if args.export_excel:
        if not args.sec_user_agent:
            parser.error("--export-excel requires --sec-user-agent")
        output_path = args.output or Path("msft-financial-analysis.xlsx")
        if output_path.suffix.lower() != ".xlsx":
            parser.error("--output must have an .xlsx extension")
        from .report_generator import export_excel

        try:
            output_path = export_excel(analyze_msft(args.sec_user_agent), output_path)
        except (OSError, EOFError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not export MSFT Excel report: {error}\n")
        print(output_path)
        return

    if args.analyze:
        if not args.sec_user_agent:
            parser.error("--analyze requires --sec-user-agent")
        try:
            report = analyze_msft(args.sec_user_agent).to_dict()
            output = json.dumps(report, indent=2, allow_nan=False)
        except (OSError, EOFError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not analyze MSFT annual financials: {error}\n")
        print(output)
        return

    if args.balance_sheet:
        if not args.sec_user_agent:
            parser.error("--balance-sheet requires --sec-user-agent")
        try:
            rows = fetch_msft_annual_balance_sheet(args.sec_user_agent)
        except (OSError, EOFError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not read SEC EDGAR annual balance sheet: {error}\n")
        print(
            "fiscal_year\tas_of_date\tmetric\tvalue\tunit\txbrl_tag\t"
            "accession\tcompany_facts_url\tfiling_index_url"
        )
        for end, values, accession in rows:
            for metric, value in values.items():
                print(
                    f"{end[:4]}\t{end}\t{metric}\t{value}\t{REVENUE_UNIT}\t"
                    f"us-gaap:{BALANCE_SHEET_TAGS[metric]}\t{accession}\t"
                    f"{COMPANY_FACTS_URL}\t{filing_index_url(accession)}"
                )
        return

    if args.income_statement or args.cash_flow:
        if args.cash_flow:
            mode, tags, fetch = "cash-flow", CASH_FLOW_TAGS, fetch_msft_annual_cash_flow
        else:
            mode, tags, fetch = "income-statement", INCOME_STATEMENT_TAGS, fetch_msft_annual_income_statement
        if not args.sec_user_agent:
            parser.error(f"--{mode} requires --sec-user-agent")
        try:
            rows = fetch(args.sec_user_agent)
        except (OSError, EOFError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not read SEC EDGAR annual {mode.replace('-', ' ')}: {error}\n")
        print(
            "fiscal_year\tperiod_start\tperiod_end\tmetric\tvalue\tunit\txbrl_tag\t"
            "accession\tcompany_facts_url\tfiling_index_url"
        )
        for start, end, values, accession in rows:
            for metric, value in values.items():
                print(
                    f"{end[:4]}\t{start}\t{end}\t{metric}\t{value}\t{REVENUE_UNIT}\t"
                    f"us-gaap:{tags[metric]}\t{accession}\t"
                    f"{COMPANY_FACTS_URL}\t{filing_index_url(accession)}"
                )
        return

    if args.revenue:
        if not args.sec_user_agent:
            parser.error("--revenue requires --sec-user-agent")
        try:
            revenue = fetch_msft_annual_revenue(args.sec_user_agent)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not read SEC EDGAR annual revenue: {error}\n")
        print(
            "fiscal_year\tperiod_start\tperiod_end\trevenue\tunit\txbrl_tag\t"
            "accession\tcompany_facts_url\tfiling_index_url"
        )
        for start, end, value, accession in revenue:
            print(
                f"{end[:4]}\t{start}\t{end}\t{value}\t{REVENUE_UNIT}\t"
                f"us-gaap:{REVENUE_TAG}\t{accession}\t{COMPANY_FACTS_URL}\t"
                f"{filing_index_url(accession)}"
            )
        return

    if args.sec_user_agent:
        try:
            filings = fetch_msft_annual_filings(args.sec_user_agent)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.exit(1, f"Could not read SEC EDGAR submissions: {error}\n")
        if not filings:
            parser.exit(1, "No recent MSFT 10-K filings found.\n")
        for period_end, accession in filings:
            print(f"{period_end}\t{accession}")
        return

    print("Research scope: MSFT, three most recent completed fiscal years.")


if __name__ == "__main__":
    main()
