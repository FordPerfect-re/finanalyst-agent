import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from finanalyst_agent import deepseek_adapter, financial_tools
from finanalyst_agent.__main__ import main
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.llm import LLMError, ToolCall, ToolResult


def function(name="analyze_msft", arguments="{}"):
    return {"id": "call_1", "type": "function", "function": {"name": name, "arguments": arguments}}


def reply(finish, **message):
    payload = {"model": "deepseek-flash", "choices": [{"finish_reason": finish, "message": message}],
               "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}}
    stream = io.BytesIO(json.dumps(payload).encode())
    stream.headers = {}
    return stream


class ToolCallingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "mock-key", "LLM_PROVIDER": "deepseek", "SEC_USER_AGENT": "Local contact",
        }, clear=True))
        self.http = self.enterContext(patch.object(deepseek_adapter, "urlopen"))
        self.analyze = self.enterContext(patch.object(financial_tools, "analyze_msft"))
        self.analyze.return_value.to_dict.return_value = {"company": {"ticker": "MSFT"}}
        self.registry = financial_tools.create_financial_tools("Local contact")
        self.model = DeepSeekTextModel()

    def test_cli_executes_existing_analysis_and_returns_result_with_call_id(self):
        call = function()
        self.http.side_effect = [reply("tool_calls", content=None, tool_calls=[call]), reply("stop", content="MSFT")]
        stdout = io.StringIO()
        with patch("sys.argv", ["finanalyst-agent", "--llm-tool-prompt", "Analyze MSFT"]), redirect_stdout(stdout):
            main()
        self.analyze.assert_called_once_with("Local contact")
        self.assertEqual(self.http.call_count, 2)
        first, second = [json.loads(entry.args[0].data) for entry in self.http.call_args_list]
        self.assertEqual(first["tools"][0]["function"]["parameters"], {
            "type": "object", "properties": {}, "additionalProperties": False,
        })
        self.assertEqual(first["tool_choice"], "required")
        self.assertEqual(first["thinking"], {"type": "disabled"})
        self.assertEqual(second["tool_choice"], "none")
        self.assertEqual(second["messages"][1]["tool_calls"], [call])
        result = second["messages"][2]
        self.assertEqual((result["role"], result["tool_call_id"]), ("tool", "call_1"))
        self.assertEqual(json.loads(result["content"]), {"ok": True, "data": {"company": {"ticker": "MSFT"}}})
        self.assertNotIn("Local contact", json.dumps([first, second]))
        output = json.loads(stdout.getvalue())
        self.assertIsNone(output["tool_error"])
        self.assertEqual(output["response"]["text"], "MSFT")
        self.assertEqual(output["tool_request"]["usage"]["total_tokens"], 14)

    def test_unknown_tool_and_invalid_parameters_do_not_execute(self):
        cases = [(function("exec"), "unknown_tool")] + [
            (function(arguments=value), "invalid_arguments") for value in ("bad", "null", "[]", '{"symbol":"AAPL"}')
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.http.side_effect = [reply("tool_calls", tool_calls=[raw]), reply("stop", content="Failed")]
                request, result, _ = financial_tools.run_tool_turn(self.model, self.registry, "Analyze MSFT")
                sent = json.loads(self.http.call_args.args[0].data)["messages"][-1]
                self.assertEqual((result.error, sent["tool_call_id"]), (expected, request.call.id))
                self.assertEqual(json.loads(sent["content"])["error"]["code"], expected)
        self.analyze.assert_not_called()

    def test_execution_failure_returns_safe_error(self):
        self.analyze.side_effect = OSError("raw-private-details")
        self.http.side_effect = [reply("tool_calls", tool_calls=[function()]), reply("stop", content="Failed")]
        _, result, _ = financial_tools.run_tool_turn(self.model, self.registry, "Analyze MSFT")
        self.assertEqual(result.error, "execution_failed")
        self.assertNotIn("raw-private-details", self.http.call_args.args[0].data.decode())

    def test_no_tool_call_or_malformed_calls_do_not_execute(self):
        cases = ((reply("stop", content="No call"), "tool_call_required"),
                 (reply("tool_calls", tool_calls=[function(), function()]), "invalid_response"),
                 (reply("tool_calls", tool_calls=[{"id": ""}]), "invalid_response"))
        for response, kind in cases:
            with self.subTest(kind=kind):
                self.http.return_value = response
                with self.assertRaises(LLMError) as caught:
                    financial_tools.run_tool_turn(self.model, self.registry, "Analyze MSFT")
                self.assertEqual(caught.exception.kind, kind)
        self.analyze.assert_not_called()
        self.assertEqual(self.http.call_count, 3)

    def test_repeated_model_call_after_result_is_not_executed(self):
        self.http.side_effect = [reply("tool_calls", tool_calls=[function()]) for _ in range(2)]
        with self.assertRaises(LLMError):
            financial_tools.run_tool_turn(self.model, self.registry, "Analyze MSFT")
        self.analyze.assert_called_once()
        self.assertEqual(self.http.call_count, 2)

    def test_mismatched_id_is_rejected_before_request(self):
        self.http.return_value = reply("tool_calls", tool_calls=[function()])
        request = self.model.request_tool("Analyze MSFT", self.registry.definitions())
        with self.assertRaises(ValueError):
            self.model.finish_tool("Analyze MSFT", request, ToolResult("wrong", "{}"))
        self.http.assert_called_once()

    def test_tool_cli_rejects_openai_before_any_request(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "openai"}), redirect_stderr(io.StringIO()) as errors:
            with patch("sys.argv", ["finanalyst-agent", "--llm-tool-prompt", "Analyze MSFT"]):
                with self.assertRaises(SystemExit) as caught:
                    main()
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("requires LLM_PROVIDER=deepseek", errors.getvalue())
        self.http.assert_not_called()
