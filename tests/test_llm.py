import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from finanalyst_agent import openai_adapter
from finanalyst_agent.__main__ import main
from finanalyst_agent.llm import LLMError, ModelResponse, TextModel, TokenUsage
from finanalyst_agent.openai_adapter import DEFAULT_MODEL, OpenAITextModel


TEST_KEY = "mock-api-key"
USAGE = {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}


def response_body(**changes):
    return {
        "status": "completed",
        "model": "gpt-5-mini-2025-08-07",
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": "联调"},
                {"type": "output_text", "text": "通过"},
            ]},
        ],
        "usage": {**USAGE, "output_tokens_details": {"reasoning_tokens": 4}},
        **changes,
    }


class OpenAIAdapterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": TEST_KEY}, clear=True))
        self.urlopen = self.enterContext(patch.object(openai_adapter, "urlopen"))
        self.model: TextModel = OpenAITextModel(timeout=7)

    def respond(self, payload):
        response = io.BytesIO(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        response.headers = Message()
        response.headers["X-Request-ID"] = "req_test"
        self.urlopen.return_value = response

    def run_cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        status = 0
        with patch("sys.argv", ["finanalyst-agent", *args]), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                main()
            except SystemExit as error:
                status = error.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_sends_authenticated_request_and_returns_actual_model_and_usage(self):
        self.respond(response_body())
        result = self.model.generate("请回复联调通过", max_output_tokens=64)
        self.assertEqual(result, ModelResponse("联调通过", "gpt-5-mini-2025-08-07", TokenUsage(**USAGE), "req_test"))
        self.urlopen.assert_called_once()
        request = self.urlopen.call_args.args[0]
        self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 7})
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(request.unredirected_hdrs["Authorization"], f"Bearer {TEST_KEY}")
        self.assertEqual(json.loads(request.data), {
            "model": DEFAULT_MODEL, "input": "请回复联调通过", "max_output_tokens": 64, "store": False,
        })

    def test_configured_model_and_missing_usage(self):
        with patch.dict(os.environ, {"OPENAI_MODEL": " gpt-custom "}):
            model = OpenAITextModel()
        payload = response_body()
        del payload["usage"]
        self.respond(payload)
        self.assertIsNone(model.generate("Hello").usage)
        self.assertEqual(json.loads(self.urlopen.call_args.args[0].data)["model"], "gpt-custom")

    def test_missing_or_malformed_key_fails_before_network(self):
        for key in ("", "abc\r\ndef"):
            with self.subTest(key=key), patch.dict(os.environ, {"OPENAI_API_KEY": key}):
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual(caught.exception.kind, "configuration")
                self.assertIn("OPENAI_API_KEY", str(caught.exception))
        self.urlopen.assert_not_called()

    def test_http_errors_keep_diagnostics_without_body_or_key(self):
        for status, kind in ((400, "invalid_request"), (401, "authentication"), (403, "permission"),
                             (404, "not_found"), (429, "rate_limit_or_quota"), (503, "http_error")):
            with self.subTest(status=status):
                headers = Message()
                headers["X-Request-ID"] = "req_error"
                body = io.BytesIO(TEST_KEY.encode())
                self.urlopen.side_effect = HTTPError(openai_adapter.RESPONSES_URL, status, TEST_KEY, headers, body)
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                error = caught.exception
                self.assertEqual((error.kind, error.http_status, error.request_id), (kind, status, "req_error"))
                self.assertNotIn(TEST_KEY, str(error))
                self.assertTrue(error.__suppress_context__)
                self.assertTrue(body.closed)

    def test_network_errors_and_timeouts(self):
        cases = (
            (URLError(OSError(TEST_KEY)), "connection"),
            (IncompleteRead(TEST_KEY.encode()), "connection"),
            (TimeoutError(TEST_KEY), "timeout"),
            (URLError(TimeoutError(TEST_KEY)), "timeout"),
        )
        for failure, kind in cases:
            with self.subTest(kind=kind, failure=type(failure).__name__):
                self.urlopen.side_effect = failure
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual(caught.exception.kind, kind)
                self.assertNotIn(TEST_KEY, str(caught.exception))

    def test_malformed_json_and_invalid_response_fields(self):
        cases = (b"{not json", [], response_body(output=None), response_body(model=None),
                 response_body(usage={**USAGE, "total_tokens": True}), response_body(status="unknown"))
        for payload in cases:
            with self.subTest(payload=payload):
                self.respond(payload)
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual((caught.exception.kind, caught.exception.request_id), ("invalid_response", "req_test"))

    def test_incomplete_response_reports_token_limit_and_server_usage(self):
        self.respond(response_body(status="incomplete", incomplete_details={"reason": "max_output_tokens"}))
        with self.assertRaises(LLMError) as caught:
            self.model.generate("Hello")
        self.assertEqual(caught.exception.kind, "incomplete_response")
        self.assertIn("output token limit", str(caught.exception))
        self.assertEqual(caught.exception.usage, TokenUsage(**USAGE))

    def test_failed_and_textless_responses_are_errors(self):
        refusal = {"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "Declined"}]}
        for payload, kind in ((response_body(status="failed"), "unfinished_response"),
                              (response_body(output=[refusal]), "no_text")):
            with self.subTest(kind=kind):
                self.respond(payload)
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual(caught.exception.kind, kind)
                self.assertEqual(caught.exception.usage, TokenUsage(**USAGE))

    def test_cli_outputs_unicode_json_and_usage(self):
        self.respond(response_body())
        status, stdout, stderr = self.run_cli("--llm-prompt", "请回复联调通过")
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), {
            "text": "联调通过", "model": "gpt-5-mini-2025-08-07", "usage": USAGE, "request_id": "req_test",
        })
        self.assertNotIn(TEST_KEY, stdout)

    def test_cli_error_uses_stderr_and_exit_one(self):
        self.urlopen.side_effect = HTTPError(openai_adapter.RESPONSES_URL, 401, TEST_KEY, None, None)
        status, stdout, stderr = self.run_cli("--llm-prompt", "Hello")
        self.assertEqual((status, stdout), (1, ""))
        self.assertIn("authentication, HTTP 401", stderr)
        self.assertNotIn(TEST_KEY, stderr)

    def test_cli_rejects_blank_prompt_and_incompatible_financial_options(self):
        for options in (("--llm-prompt", " "), ("--llm-prompt", "Hello", "--analyze"),
                        ("--llm-prompt", "Hello", "--sec-user-agent", "Test contact")):
            with self.subTest(options=options):
                status, stdout, stderr = self.run_cli(*options)
                self.assertEqual((status, stdout), (2, ""))
                self.assertIn("error:", stderr)
        self.urlopen.assert_not_called()
