import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from langsmith.utils import tracing_is_enabled
from openpyxl import load_workbook

from finanalyst_agent import agent_loop, deepseek_adapter, edgar, financial_tools
from finanalyst_agent.__main__ import main
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.langgraph_harness import run_langgraph_agent
from finanalyst_agent.llm import ToolResult
from test_agent_loop import calls, export_call
from test_analysis import sec_fixtures
from test_run_trace import CONTACT, SECRET, http_error
from test_tool_calling import function, reply


class LangGraphHarnessTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.report_root = directory / "agent"
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": SECRET, "LLM_PROVIDER": "deepseek"}, clear=True))
        self.enterContext(patch("finanalyst_agent.__main__.AGENT_REPORT_ROOT", self.report_root))
        self.http = self.enterContext(patch.object(deepseek_adapter, "urlopen"))
        self.sleep = self.enterContext(patch.object(agent_loop, "sleep"))
        submissions, facts = sec_fixtures()
        pinned = {edgar.SUBMISSIONS_URL: submissions, edgar.COMPANY_FACTS_URL: {"facts": {"us-gaap": facts}}}
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=lambda url, _: pinned[url]))
        self.registry = financial_tools.create_financial_tools(CONTACT, report_root=self.report_root)

    def run_graph(self, **limits):
        return run_langgraph_agent(DeepSeekTextModel(), self.registry, "Private graph prompt", **limits)

    def run_cli(self, *options, agent=True):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["finanalyst-agent", "--agent-harness", "langgraph", *options]
        if agent:
            argv += ["--llm-agent-prompt", "Private graph prompt", "--sec-user-agent", CONTACT]
        code = 0
        with patch("sys.argv", argv), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                main()
            except SystemExit as error:
                code = error.code
        return code, json.loads(stdout.getvalue()) if stdout.getvalue() else None, stderr.getvalue()

    def test_cli_runs_graph_chat_with_one_request(self):
        self.http.return_value = reply("stop", content="Hello from the model.")
        with patch("finanalyst_agent.agent_harness.run_agent", side_effect=AssertionError("Unexpected baseline")):
            code, output, stderr = self.run_cli()
        self.assertEqual((code, stderr, output["status"], output["text"]), (0, "", "completed", "Hello from the model."))
        self.assertEqual((output["model_request_count"], output["tool_call_count"]), (1, 0))
        self.sec.assert_not_called()

    def test_cli_rejects_harness_for_non_agent_entry_points(self):
        code, output, stderr = self.run_cli("--revenue", agent=False)
        self.assertEqual((code, output), (2, None))
        self.assertIn("--agent-harness requires --llm-agent-prompt", stderr)
        self.http.assert_not_called()

    def test_single_tool_round_returns_payload_and_preserves_reasoning_history(self):
        self.http.side_effect = [
            reply("tool_calls", content=None, tool_calls=[function()], reasoning_content="private reasoning"),
            reply("stop", content="FY2026 331839000000"),
        ]
        result = self.run_graph(max_tool_calls=1)
        self.assertEqual((result.termination, result.text, result.model_request_count, len(result.executions)),
                         ("completed", "FY2026 331839000000", 2, 1))
        second = json.loads(self.http.call_args.args[0].data)["messages"]
        self.assertEqual(second[1]["reasoning_content"], "private reasoning")
        self.assertEqual(second[2]["tool_call_id"], "call_1")
        self.assertEqual(json.loads(second[2]["content"])["data"]["company"]["ticker"], "MSFT")
        self.assertEqual(self.sec.call_args_list, [call(edgar.SUBMISSIONS_URL, CONTACT), call(edgar.COMPANY_FACTS_URL, CONTACT)])

    def test_multi_tool_batch_runs_in_request_order(self):
        self.http.side_effect = [calls(function(), export_call()), reply("stop", content="Report ready.")]
        result = self.run_graph()
        self.assertEqual(result.termination, "completed")
        self.assertEqual([(item.call.name, item.round_number, item.error_code) for item in result.executions],
                         [("analyze_msft", 1, None), ("export_msft_excel", 1, None)])
        messages = json.loads(self.http.call_args.args[0].data)["messages"]
        self.assertEqual([item["tool_call_id"] for item in messages[2:]], ["call_1", "call_export"])
        self.assertEqual(len(list(self.report_root.glob("*/*.xlsx"))), 1)

    def test_unknown_tools_and_invalid_arguments_return_errors_without_side_effects(self):
        unknown = {**function("unknown_financial_tool"), "id": "unknown"}
        self.http.side_effect = [calls(unknown, export_call(arguments='{"year":2026}')), reply("stop", content="Unavailable.")]
        result = self.run_graph()
        self.assertEqual(result.status, "completed")
        self.assertEqual([entry.error_code for entry in result.executions], ["unknown_tool", "invalid_arguments"])
        self.sec.assert_not_called()
        self.assertFalse(self.report_root.exists())

    def test_round_request_and_tool_budgets_reject_unreturnable_batches(self):
        for limits, expected in (({"max_rounds": 1}, "round_limit"), ({"max_model_requests": 1}, "model_request_limit"),
                                 ({"max_tool_calls": 1}, "tool_limit")):
            with self.subTest(limits=limits):
                self.http.side_effect = [calls(function(), export_call())]
                result = self.run_graph(**limits)
                self.assertEqual((result.termination, result.model_request_count, result.executions), (expected, 1, ()))
        self.sec.assert_not_called()
        self.assertFalse(self.report_root.exists())

    def test_model_budget_stops_retry_before_backoff(self):
        self.http.side_effect = [TimeoutError("model timeout")]
        result = self.run_graph(max_model_requests=1)
        self.assertEqual((result.termination, result.model_request_count), ("model_request_limit", 1))
        self.assertEqual(result.attempts[0].error_code, "timeout")
        self.sleep.assert_not_called()

    def test_duplicate_ids_within_a_batch_are_rejected_before_any_tool_runs(self):
        self.http.side_effect = [calls(function(), export_call(call_id="call_1"))]
        result = self.run_graph()
        self.assertEqual((result.termination, result.executions), ("invalid_tool_call", ()))
        self.sec.assert_not_called()

    def test_later_call_id_reuse_preserves_previous_analysis_without_reexecution(self):
        self.http.side_effect = [calls(function()), calls(export_call(call_id="call_1"))]
        result = self.run_graph()
        self.assertEqual((result.status, result.termination), ("partial_success", "invalid_tool_call"))
        self.assertEqual([item.call.name for item in result.executions], ["analyze_msft"])
        self.assertEqual(self.sec.call_count, 2)
        self.assertFalse(self.report_root.exists())

    def test_mismatched_result_id_stops_before_remainder_of_batch(self):
        self.http.side_effect = [calls(function(), export_call())]
        with patch.object(self.registry, "execute", return_value=ToolResult("wrong-id", "{}")) as execute:
            result = self.run_graph()
        self.assertEqual((result.termination, result.executions[0].error_code), ("invalid_tool_call", "call_id_mismatch"))
        execute.assert_called_once()
        self.assertEqual(result.model_request_count, 1)

    def test_distinct_call_ids_reuse_successful_analysis_and_workbook_within_one_task(self):
        repeated_analysis = {**function(), "id": "analyze_again"}
        self.http.side_effect = [
            calls(function(), repeated_analysis),
            calls(export_call(), export_call(call_id="export_again")),
            reply("stop", content="Done."),
        ]
        with patch.object(financial_tools, "_export_report", wraps=financial_tools._export_report) as export:
            result = self.run_graph()
        self.assertEqual((result.termination, len(result.executions), self.sec.call_count), ("completed", 4, 2))
        export.assert_called_once()
        for a, b in (result.executions[:2], result.executions[2:]):
            self.assertEqual(a.result.content, b.result.content)
            self.assertIsNone(a.error_code)
            self.assertIsNone(b.error_code)
        self.assertEqual(len(list(self.report_root.glob("*/*.xlsx"))), 1)

    def test_compiled_graph_starts_each_cli_task_with_a_fresh_registry(self):
        self.http.side_effect = [
            calls(function(), export_call()), reply("stop", content="Done once."),
            calls(function(), export_call()), reply("stop", content="Done twice."),
        ]
        first = self.run_cli()[1]
        second = self.run_cli()[1]
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertNotEqual(first["tools"][1]["report_path"], second["tools"][1]["report_path"])
        self.assertEqual(self.sec.call_count, 4)

    def test_terminal_failure_after_backoff_restores_analysis_and_workbook_with_safe_trace(self):
        self.http.side_effect = [
            reply("tool_calls", content=None, tool_calls=[function()], reasoning_content="private graph reasoning"),
            calls(export_call()),
            TimeoutError("private transport error"),
            http_error(401, request_id=SECRET),
        ]
        code, result, _ = self.run_cli()
        self.assertEqual((code, result["status"], result["termination"]), (1, "partial_success", "model_error"))
        self.assertEqual((result["model_request_count"], result["tool_call_count"], result["requests_with_unknown_usage"]),
                         (4, 2, 2))
        self.sleep.assert_called_once_with(0.5)
        self.assertEqual(self.http.call_args_list[-2].args[0].data, self.http.call_args_list[-1].args[0].data)
        self.assertEqual(self.sec.call_count, 2)
        self.assertEqual(len(list(self.report_root.glob("*/*.xlsx"))), 1)
        workbook = load_workbook(result["tools"][1]["report_path"], read_only=True)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook["Income Statement"]["D7"].value, 331_839_000_000)
        analysis = json.loads(Path(result["partial_analysis_path"]).read_text(encoding="utf-8"))
        self.assertEqual((analysis["company"]["ticker"], len(analysis["facts"])), ("MSFT", 45))
        trace = Path(result["trace_path"]).read_text(encoding="utf-8")
        for text in ("Private graph prompt", "private graph reasoning", "private transport error", CONTACT, SECRET):
            self.assertNotIn(text, trace)

    def test_cloud_tracing_stays_disabled_even_when_enabled_in_environment(self):
        def response(*args, **kwargs):
            self.assertFalse(tracing_is_enabled())
            return reply("stop", content="Local run.")

        self.http.side_effect = response
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true"}):
            self.assertTrue(tracing_is_enabled())
            self.assertEqual(self.run_graph().termination, "completed")
            self.assertTrue(tracing_is_enabled())

    def test_graph_recursion_allows_larger_valid_application_budgets(self):
        self.registry.register("local_tool", "A no-op test tool.", lambda: {})
        self.http.side_effect = [
            calls({**function("local_tool"), "id": f"call_{n}"}) for n in range(17)
        ] + [reply("stop", content="Done.")]
        result = self.run_graph(max_rounds=18, max_tool_calls=17)
        self.assertEqual((result.termination, result.model_request_count, len(result.executions)), ("completed", 18, 17))
