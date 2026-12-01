import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from email.message import Message
from pathlib import Path
from ssl import SSLCertVerificationError
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from unittest.mock import call, patch

from openpyxl import load_workbook

from finanalyst_agent import agent_loop, deepseek_adapter, edgar, financial_tools
from finanalyst_agent.__main__ import main
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from test_agent_loop import calls, export_call
from test_analysis import sec_fixtures
from test_tool_calling import function, reply


SECRET = "sk-test-secret-for-trace"
CONTACT = "Local Analyst analyst@example.test"


def http_error(status, *, retry_after=None, request_id="req_error"):
    headers = Message()
    headers["X-Request-ID"] = request_id
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError("https://api.deepseek.com/chat/completions", status, SECRET, headers, io.BytesIO(SECRET.encode()))


class RunTraceTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.report_root = self.directory / "agent"
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": SECRET, "LLM_PROVIDER": "deepseek"}, clear=True))
        self.enterContext(patch("finanalyst_agent.__main__.AGENT_REPORT_ROOT", self.report_root))
        self.http = self.enterContext(patch.object(deepseek_adapter, "urlopen"))
        self.sleep = self.enterContext(patch.object(agent_loop, "sleep"))
        submissions, facts = sec_fixtures()
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=[
            submissions, {"facts": {"us-gaap": facts}},
        ]))
        self.registry = financial_tools.create_financial_tools(CONTACT, report_root=self.report_root)

    def run_cli(self, prompt="private-task-text"):
        stdout = io.StringIO()
        status = 0
        argv = ["finanalyst-agent", "--llm-agent-prompt", prompt, "--sec-user-agent", CONTACT,
                "--agent-harness", "baseline"]
        with patch("sys.argv", argv), redirect_stdout(stdout):
            try:
                main()
            except SystemExit as error:
                status = error.code
        output = json.loads(stdout.getvalue())
        trace_path = Path(output["trace_path"]) if output["trace_path"] else None
        return status, output, json.loads(trace_path.read_text(encoding="utf-8")) if trace_path is not None else None

    def test_completed_run_has_unique_trace_and_timing(self):
        self.http.side_effect = [reply("stop", content="private-model-text") for _ in range(2)]
        status, output, trace = self.run_cli()
        _, other, _ = self.run_cli()
        self.assertEqual(status, 0)
        self.assertNotEqual(output["run_id"], other["run_id"])
        self.assertEqual(Path(output["trace_path"]), self.directory / "agent-runs" / output["run_id"] / "trace.json")
        self.assertEqual((trace["status"], trace["termination"], trace["configured_model"]),
                         ("completed", "completed", "deepseek-flash"))
        self.assertEqual(trace["run_id"], output["run_id"])
        self.assertGreaterEqual(datetime.fromisoformat(trace["ended_at"]), datetime.fromisoformat(trace["started_at"]))
        self.assertGreaterEqual(trace["elapsed_seconds"], trace["model_attempts"][0]["elapsed_seconds"])
        self.assertEqual((trace["model_request_count"], trace["tool_call_count"]), (1, 0))
        self.assertEqual(trace["usage"], {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14})
        self.assertNotIn("private-", Path(output["trace_path"]).read_text(encoding="utf-8"))

    def test_connection_and_rate_limit_retry_the_same_round(self):
        self.http.side_effect = [URLError(OSError("offline")), http_error(429, retry_after="2"), reply("stop", content="Done")]
        status, output, trace = self.run_cli()
        self.assertEqual((status, output["status"], len(output["rounds"])), (0, "completed", 1))
        self.assertEqual(trace["model_request_count"], 3)
        self.sleep.assert_has_calls([call(0.5), call(2.0)])
        self.assertEqual(len({request.args[0].data for request in self.http.call_args_list}), 1)
        attempts = trace["model_attempts"]
        self.assertEqual([item["round_number"] for item in attempts], [1, 1, 1])
        self.assertEqual([item["attempt_number"] for item in attempts], [1, 2, 3])
        self.assertEqual([item["error_code"] for item in attempts], ["connection", "rate_limit_or_quota", None])
        self.assertEqual(attempts[1]["http_status"], 429)
        self.assertIsNone(attempts[0]["usage"])
        self.assertIsNone(attempts[1]["usage"])
        self.assertEqual(trace["requests_with_unknown_usage"], 2)
        self.assertEqual(trace["usage"]["total_tokens"], 14)

    def test_nonrecoverable_errors_do_not_retry(self):
        failures = [(http_error(status), code) for status, code in (
            (401, "authentication"), (402, "insufficient_balance"), (422, "invalid_request"),
        )]
        failures.append((URLError(SSLCertVerificationError("cert")), "tls_verification"))
        for failure, code in failures:
            with self.subTest(code=code):
                self.http.side_effect = [failure]
                status, _, trace = self.run_cli()
                self.assertEqual((status, trace["status"], trace["termination"]), (1, "failed", "model_error"))
                self.assertEqual(trace["model_request_count"], 1)
                self.assertEqual(trace["model_attempts"][0]["error_code"], code)
                self.assertIsNone(trace["usage"])
        self.sleep.assert_not_called()

    def test_provider_retry_delay_over_cap_stops_without_sleep(self):
        self.http.side_effect = [http_error(429, retry_after="60")]
        result = agent_loop.run_agent(DeepSeekTextModel(), self.registry, "Say hello")
        self.assertEqual((result.termination, result.model_request_count), ("model_error", 1))
        self.sleep.assert_not_called()

    def test_per_round_retry_limit_stops_before_task_budget(self):
        self.http.side_effect = [TimeoutError("timeout") for _ in range(3)]
        status, _, trace = self.run_cli()
        self.assertEqual((status, trace["termination"], trace["model_request_count"]), (1, "model_error", 3))
        self.assertEqual([item["retry_in_seconds"] for item in trace["model_attempts"]], [0.5, 1.0, None])
        self.assertEqual(trace["limits"]["model_requests"], 5)

    def test_request_budget_prevents_retry_and_unreturnable_tool(self):
        self.http.side_effect = [TimeoutError("timeout"), TimeoutError("timeout")]
        exhausted = agent_loop.run_agent(DeepSeekTextModel(), self.registry, "Analyze", max_model_requests=2)
        self.assertEqual((exhausted.termination, exhausted.model_request_count), ("model_request_limit", 2))
        self.http.side_effect = [TimeoutError("timeout"), calls(function())]
        proposed = agent_loop.run_agent(DeepSeekTextModel(), self.registry, "Analyze", max_model_requests=2)
        self.assertEqual((proposed.termination, proposed.model_request_count), ("model_request_limit", 2))
        self.assertEqual(proposed.executions, ())
        self.sec.assert_not_called()

    def test_final_model_failure_preserves_workbook_and_analysis(self):
        self.http.side_effect = [calls(function()), calls(export_call()), TimeoutError("wait"), http_error(401)]
        status, output, trace = self.run_cli()
        self.assertEqual((status, trace["status"], trace["termination"]), (1, "partial_success", "model_error"))
        self.assertEqual((trace["model_round_count"], trace["model_request_count"], trace["tool_call_count"]), (3, 4, 2))
        self.assertEqual([item["call_id"] for item in trace["tools"]], ["call_1", "call_export"])
        self.assertEqual([item["status"] for item in trace["tools"]], ["succeeded", "succeeded"])
        self.assertEqual(trace["usage"]["total_tokens"], 28)
        self.assertEqual(trace["requests_with_unknown_usage"], 2)
        self.assertIsNone(output["text"])
        self.assertEqual(self.sec.call_count, 2)
        self.assertEqual(len(list(self.report_root.glob("*/*.xlsx"))), 1)
        workbook = Path(output["tools"][1]["report_path"])
        book = load_workbook(workbook, read_only=True)
        self.addCleanup(book.close)
        self.assertEqual(book["Income Statement"]["D7"].value, 331_839_000_000)
        self.assertEqual(trace["tools"][1]["report_relative_path"], workbook.relative_to(self.report_root).as_posix())
        analysis_path = Path(output["partial_analysis_path"])
        self.assertEqual(analysis_path.name, trace["partial_analysis"])
        analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
        self.assertEqual(analysis["company"]["ticker"], "MSFT")
        self.assertEqual(len(analysis["facts"]), 45)
        self.assertEqual(self.http.call_args_list[-2].args[0].data, self.http.call_args_list[-1].args[0].data)

    def test_analysis_only_partial_success_is_recoverable(self):
        self.http.side_effect = [calls(function()), reply("length", content="unusable summary")]
        status, output, trace = self.run_cli()
        self.assertEqual((status, output["status"], trace["tool_call_count"]), (1, "partial_success", 1))
        self.assertTrue(Path(output["partial_analysis_path"]).is_file())
        self.assertFalse(self.report_root.exists())

    def test_trace_omits_payloads_and_filters_secret_metadata(self):
        unregistered = {**function(SECRET), "id": f"call_{SECRET}"}
        invalid = {**function(arguments=json.dumps({"token": SECRET})), "id": "invalid-args"}
        self.http.side_effect = [calls(unregistered, invalid), http_error(401, request_id=SECRET)]
        status, output, trace = self.run_cli(prompt=f"Private prompt with {SECRET}")
        self.assertEqual(status, 1)
        raw = Path(output["trace_path"]).read_text(encoding="utf-8")
        for text in (SECRET, "Authorization", "Bearer", CONTACT, "Private prompt", "requires an empty JSON object"):
            self.assertNotIn(text, raw)
        self.assertEqual([tool["error_code"] for tool in trace["tools"]], ["unknown_tool", "invalid_arguments"])
        self.assertIsNone(trace["tools"][0]["tool_name"])
        self.assertIsNone(trace["tools"][0]["call_id"])
        self.assertIsNone(trace["model_attempts"][1]["request_id"])
        self.sec.assert_not_called()

    def test_unavailable_trace_directory_reports_failure_without_losing_workbook(self):
        outside = self.directory / "outside"
        outside.mkdir()
        try:
            (self.directory / "agent-runs").symlink_to(outside, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows account lacks permission to create symbolic links")
            raise
        self.http.side_effect = [calls(function()), calls(export_call()), reply("stop", content="Done")]
        status, output, trace = self.run_cli()
        self.assertEqual((status, trace), (1, None))
        self.assertIsNotNone(output["trace_error"])
        self.assertTrue(Path(output["tools"][1]["report_path"]).is_file())
        self.assertEqual(list(outside.iterdir()), [])

    def test_invalid_provider_still_writes_a_run_with_no_requests(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "openai"}):
            status, output, trace = self.run_cli()
        self.assertEqual((status, trace["status"], trace["termination"]), (1, "failed", "configuration_error"))
        self.assertEqual((trace["model_request_count"], trace["model_attempts"]), (0, []))
        self.assertIn("LLM_PROVIDER=deepseek", output["error"])
        self.assertIsNone(trace["usage"])
        self.http.assert_not_called()

    def test_thinking_tool_history_is_replayed_and_not_written_to_trace(self):
        first = reply("tool_calls", content=None, tool_calls=[function()], reasoning_content="private-step-one")
        second = reply("tool_calls", content=None, tool_calls=[export_call()], reasoning_content="private-step-two")
        last = reply("stop", content="Done", reasoning_content="private-step-final")
        self.http.side_effect = [first, second, last]
        status, output, _ = self.run_cli()
        self.assertEqual(status, 0)
        requests = [json.loads(entry.args[0].data) for entry in self.http.call_args_list]
        self.assertTrue(all(request["thinking"] == {"type": "enabled"} for request in requests))
        self.assertTrue(all(request["reasoning_effort"] == "low" for request in requests))
        self.assertEqual(requests[1]["messages"][1]["reasoning_content"], "private-step-one")
        self.assertEqual([requests[2]["messages"][index]["reasoning_content"] for index in (1, 3)],
                         ["private-step-one", "private-step-two"])
        self.assertNotIn("private-step", Path(output["trace_path"]).read_text(encoding="utf-8"))
        self.assertNotIn("private-step", json.dumps(output))
