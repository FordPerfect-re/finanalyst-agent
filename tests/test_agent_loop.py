import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

from finanalyst_agent import deepseek_adapter, edgar, financial_tools
from finanalyst_agent.__main__ import main
from finanalyst_agent.agent_loop import run_agent
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.llm import TokenUsage, ToolCall, ToolResult
from test_analysis import sec_fixtures
from test_tool_calling import function, reply


def calls(*tools):
    return reply("tool_calls", content=None, tool_calls=list(tools))


def export_call(call_id="call_export", arguments="{}"):
    return {**function("export_msft_excel", arguments), "id": call_id}


class AgentTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.directory = Path(directory).resolve()
        self.report_root = self.directory / "agent"
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "mock-key", "LLM_PROVIDER": "deepseek"}, clear=True))
        self.http = self.enterContext(patch.object(deepseek_adapter, "urlopen"))
        submissions, facts = sec_fixtures()
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=[
            submissions, {"facts": {"us-gaap": facts}},
        ]))
        self.model = DeepSeekTextModel()
        self.registry = financial_tools.create_financial_tools("Local contact", report_root=self.report_root)

    def run_cli(self, *options):
        stdout = io.StringIO()
        with patch("sys.argv", ["finanalyst-agent", *options]), redirect_stdout(stdout):
            with patch("finanalyst_agent.__main__.AGENT_REPORT_ROOT", self.report_root):
                main()
        return json.loads(stdout.getvalue())

    def request_bodies(self):
        return [json.loads(entry.args[0].data) for entry in self.http.call_args_list]

    def test_chat_ends_without_tools_or_sec_configuration(self):
        self.http.return_value = reply("stop", content="Hello!")
        result = self.run_cli("--llm-agent-prompt", "Say hello.", "--agent-harness", "baseline")
        self.assertEqual((result["termination"], result["text"], result["tools"]), ("completed", "Hello!", []))
        self.assertEqual(result["usage"], {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14})
        self.assertEqual(self.request_bodies()[0]["tool_choice"], "auto")
        self.sec.assert_not_called()
        self.assertFalse(self.report_root.exists())

    def test_analysis_and_export_cli_preserve_history_and_write_real_workbook(self):
        self.http.side_effect = [calls(function()), calls(export_call()), reply("stop", content="Report saved.")]
        result = self.run_cli("--llm-agent-prompt", "Analyze MSFT and export Excel", "--sec-user-agent", "Local contact",
                              "--agent-harness", "baseline")
        first, second, third = self.request_bodies()
        self.assertEqual([body["tool_choice"] for body in (first, second, third)], ["auto"] * 3)
        self.assertEqual(len(first["tools"]), 2)
        self.assertEqual([entry["role"] for entry in third["messages"]], ["user", "assistant", "tool", "assistant", "tool"])
        self.assertEqual(third["messages"][:3], second["messages"])
        self.assertNotIn("Local contact", json.dumps(third))
        self.assertEqual(second["messages"][2]["tool_call_id"], "call_1")
        self.assertEqual(third["messages"][4]["tool_call_id"], "call_export")
        self.assertEqual([item["name"] for item in result["tools"]], ["analyze_msft", "export_msft_excel"])
        report = Path(result["tools"][1]["report_path"])
        self.assertTrue(report.is_relative_to(self.report_root))
        self.assertEqual(json.loads(third["messages"][4]["content"])["data"]["path"], report.relative_to(self.report_root).as_posix())
        book = load_workbook(report, read_only=True)
        self.addCleanup(book.close)
        self.assertEqual(book["Income Statement"]["D7"].value, 331_839_000_000)
        self.assertEqual(result["usage"]["total_tokens"], 42)
        self.assertEqual([entry["usage"]["total_tokens"] for entry in result["rounds"]], [14, 14, 14])
        self.assertEqual(self.sec.call_count, 2)

    def test_tools_reuse_analysis_and_report_within_task(self):
        first = self.registry.execute(ToolCall("a", "analyze_msft", "{}"))
        second = self.registry.execute(ToolCall("b", "analyze_msft", "{}"))
        self.assertEqual(first.content, second.content)
        self.assertEqual(self.sec.call_count, 2)
        first_report = self.registry.execute(ToolCall("c", "export_msft_excel", "{}"))
        second_report = self.registry.execute(ToolCall("d", "export_msft_excel", "{}"))
        self.assertIsNone(first_report.error)
        self.assertEqual(first_report.content, second_report.content)
        self.assertEqual(len(list(self.report_root.glob("*/*.xlsx"))), 1)
        self.assertEqual(self.sec.call_count, 2)

    def test_unknown_and_invalid_calls_return_errors_with_ids_without_execution(self):
        unknown = {**function("shell"), "id": "call_unknown"}
        self.http.side_effect = [calls(unknown, export_call(arguments='{"path":"../../escape.xlsx"}')),
                                 reply("stop", content="Cannot run either tool.")]
        result = run_agent(self.model, self.registry, "Run invalid tools")
        self.assertEqual([entry.result.error for entry in result.executions], ["unknown_tool", "invalid_arguments"])
        self.assertEqual([entry["tool_call_id"] for entry in self.request_bodies()[1]["messages"][-2:]],
                         ["call_unknown", "call_export"])
        self.sec.assert_not_called()
        self.assertFalse(self.report_root.exists())

    def test_export_without_analysis_is_refused(self):
        early = self.registry.execute(ToolCall("early", "export_msft_excel", "{}"))
        self.assertEqual(early.error, "analysis_required")
        self.sec.assert_not_called()

    def test_export_through_symlink_is_refused(self):
        outside = self.directory / "outside"
        outside.mkdir()
        parent_link = self.directory / "link"
        try:
            parent_link.symlink_to(outside, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows account lacks permission to create symbolic links")
            raise
        registry = financial_tools.create_financial_tools("Local contact", report_root=parent_link / "agent")
        self.assertIsNone(registry.execute(ToolCall("analysis", "analyze_msft", "{}")).error)
        result = registry.execute(ToolCall("export", "export_msft_excel", "{}"))
        self.assertEqual(result.error, "invalid_report_directory")
        self.assertEqual(list(outside.iterdir()), [])

    def test_last_model_round_does_not_execute_an_unreturnable_tool(self):
        self.http.side_effect = [calls(function()), calls(export_call())]
        result = run_agent(self.model, self.registry, "Export", max_rounds=2)
        self.assertEqual((result.termination, len(result.rounds), len(result.executions)), ("round_limit", 2, 1))
        self.assertEqual(result.usage, TokenUsage(20, 8, 28))
        self.assertFalse(self.report_root.exists())

    def test_over_budget_batch_is_rejected_before_first_tool(self):
        self.http.return_value = calls(function(), export_call())
        result = run_agent(self.model, self.registry, "Export", max_tool_calls=1)
        self.assertEqual((result.termination, result.executions), ("tool_limit", ()))
        self.http.assert_called_once()
        self.sec.assert_not_called()

    def test_exact_tool_budget_still_allows_final_text(self):
        self.http.side_effect = [calls(function()), reply("stop", content="Done.")]
        result = run_agent(self.model, self.registry, "Analyze MSFT", max_tool_calls=1)
        self.assertEqual((result.termination, result.text, len(result.executions)), ("completed", "Done.", 1))

    def test_call_id_reuse_and_mismatched_results_do_not_continue(self):
        self.http.side_effect = [calls(function()), calls(export_call(call_id="call_1"))]
        duplicate = run_agent(self.model, self.registry, "Export")
        self.assertEqual((duplicate.termination, len(duplicate.executions)), ("invalid_tool_call", 1))
        self.http.side_effect = [calls(function())]
        with patch.object(self.registry, "execute", return_value=ToolResult("wrong", "{}")):
            mismatch = run_agent(self.model, self.registry, "Analyze MSFT")
        self.assertEqual((mismatch.termination, len(mismatch.rounds)), ("invalid_tool_call", 1))
        self.assertFalse(self.report_root.exists())

    def test_model_error_after_tool_preserves_reported_usage(self):
        self.http.side_effect = [calls(function()), reply("length", content="partial")]
        result = run_agent(self.model, self.registry, "Analyze MSFT")
        self.assertEqual((result.termination, result.text), ("model_error", None))
        self.assertIn("incomplete_response", result.error)
        self.assertEqual(result.usage, TokenUsage(20, 8, 28))

    def test_invalid_limits_fail_before_any_model_request(self):
        for limits in ({"max_rounds": 0}, {"max_tool_calls": -1}, {"max_tool_calls": float("inf")}):
            with self.subTest(limits=limits):
                with self.assertRaises(ValueError):
                    run_agent(self.model, self.registry, "Analyze MSFT", **limits)
        self.http.assert_not_called()
