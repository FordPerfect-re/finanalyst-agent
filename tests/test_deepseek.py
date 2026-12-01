import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from finanalyst_agent import deepseek_adapter, openai_adapter
from finanalyst_agent.__main__ import main
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.llm import LLMError, ModelResponse, TextModel, TokenUsage, create_text_model


TEST_KEY = "deepseek-mock-key"
API_USAGE = {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16}
USAGE = TokenUsage(input_tokens=11, output_tokens=5, total_tokens=16)


def completion(*, content="联调通过", finish_reason="stop", **changes):
    return {
        "id": "completion-test",
        "model": "deepseek-flash-test-revision",
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}],
        "usage": API_USAGE,
        **changes,
    }


class DeepSeekTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": TEST_KEY}, clear=True))
        self.urlopen = self.enterContext(patch.object(deepseek_adapter, "urlopen"))
        self.openai_urlopen = self.enterContext(patch.object(openai_adapter, "urlopen"))
        self.model: TextModel = DeepSeekTextModel(timeout=8)

    def respond(self, payload, *, request_id="req_deepseek_test"):
        response = io.BytesIO(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        response.headers = Message()
        if request_id is not None:
            response.headers["X-Request-ID"] = request_id
        self.urlopen.return_value = response

    def run_cli(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        status = 0
        with patch("sys.argv", ["finanalyst-agent", "--llm-prompt", "请回复联调通过"]):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                try:
                    main()
                except SystemExit as error:
                    status = error.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_request_disables_thinking_and_returns_reported_model_and_usage(self):
        self.respond(completion())
        response = self.model.generate("请回复联调通过", max_output_tokens=32)
        self.assertEqual(response, ModelResponse("联调通过", "deepseek-flash-test-revision", USAGE, "req_deepseek_test"))
        self.urlopen.assert_called_once()
        self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 8})
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(request.unredirected_hdrs["Authorization"], f"Bearer {TEST_KEY}")
        self.assertEqual(json.loads(request.data), {
            "model": "deepseek-flash",
            "messages": [{"role": "user", "content": "请回复联调通过"}],
            "thinking": {"type": "disabled"},
            "max_tokens": 32,
            "stream": False,
        })

    def test_model_env_override_and_explicit_model(self):
        with patch.dict(os.environ, {"DEEPSEEK_MODEL": " deepseek-v4-pro "}):
            for model, expected in ((DeepSeekTextModel(), "deepseek-v4-pro"),
                                    (DeepSeekTextModel(" deepseek-flash "), "deepseek-flash")):
                with self.subTest(expected=expected):
                    self.respond(completion())
                    model.generate("Hello")
                    self.assertEqual(json.loads(self.urlopen.call_args.args[0].data)["model"], expected)

    def test_omitted_usage_and_request_id_are_optional(self):
        payload = completion()
        del payload["usage"]
        self.respond(payload, request_id=None)
        response = self.model.generate("Hello")
        self.assertEqual((response.usage, response.request_id), (None, None))

    def test_missing_or_invalid_key_never_uses_openai_key(self):
        for key in ("", "abc\r\ndef"):
            with self.subTest(key=key), patch.dict(os.environ, {"DEEPSEEK_API_KEY": key, "OPENAI_API_KEY": "other-key"}):
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual(caught.exception.kind, "configuration")
                self.assertIn("DEEPSEEK_API_KEY", str(caught.exception))
        self.urlopen.assert_not_called()
        self.openai_urlopen.assert_not_called()

    def test_http_errors_are_classified_without_exposing_raw_error(self):
        cases = ((400, "invalid_request"), (401, "authentication"), (402, "insufficient_balance"),
                 (422, "invalid_request"), (429, "rate_limit_or_quota"), (503, "http_error"))
        for status, kind in cases:
            with self.subTest(status=status):
                headers = Message()
                headers["X-Request-ID"] = "req_error"
                body = io.BytesIO(TEST_KEY.encode())
                self.urlopen.side_effect = HTTPError(deepseek_adapter.CHAT_COMPLETIONS_URL, status, TEST_KEY, headers, body)
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                error = caught.exception
                self.assertEqual((error.kind, error.http_status, error.request_id), (kind, status, "req_error"))
                self.assertNotIn(TEST_KEY, str(error))
                self.assertTrue(error.__suppress_context__)

    def test_connection_and_socket_timeout(self):
        for failure, kind in ((URLError(OSError(TEST_KEY)), "connection"),
                              (URLError(TimeoutError(TEST_KEY)), "timeout")):
            with self.subTest(kind=kind):
                self.urlopen.side_effect = failure
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual(caught.exception.kind, kind)
                self.assertNotIn(TEST_KEY, str(caught.exception))

    def test_incomplete_response_preserves_usage(self):
        cases = (("length", "incomplete_response"), ("content_filter", "incomplete_response"),
                 ("aborted", "unfinished_response"), ("insufficient_system_resource", "unfinished_response"),
                 ("tool_calls", "no_text"))
        for reason, kind in cases:
            with self.subTest(reason=reason):
                self.respond(completion(finish_reason=reason, content=None))
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual((caught.exception.kind, caught.exception.usage), (kind, USAGE))

    def test_malformed_and_textless_responses(self):
        cases = ((b"{not json", "invalid_response"), (completion(model=None), "invalid_response"),
                 (completion(usage={**API_USAGE, "completion_tokens": False}), "invalid_response"),
                 (completion(finish_reason=[]), "invalid_response"), (completion(choices=[]), "no_text"),
                 (completion(content="  "), "no_text"), (completion(content=None), "no_text"))
        for payload, kind in cases:
            with self.subTest(payload=payload):
                self.respond(payload)
                with self.assertRaises(LLMError) as caught:
                    self.model.generate("Hello")
                self.assertEqual((caught.exception.kind, caught.exception.request_id), (kind, "req_deepseek_test"))

    def test_cli_selects_deepseek_and_preserves_json_contract(self):
        self.respond(completion())
        with patch.dict(os.environ, {"LLM_PROVIDER": " DeepSeek "}):
            status, stdout, stderr = self.run_cli()
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), {
            "text": "联调通过",
            "model": "deepseek-flash-test-revision",
            "usage": {"input_tokens": 11, "output_tokens": 5, "total_tokens": 16},
            "request_id": "req_deepseek_test",
        })
        self.assertNotIn(TEST_KEY, stdout)
        self.openai_urlopen.assert_not_called()

    def test_provider_default_explicit_openai_and_invalid_selection(self):
        self.assertIsInstance(create_text_model(), openai_adapter.OpenAITextModel)
        with patch.dict(os.environ, {"LLM_PROVIDER": "openai"}):
            self.assertIsInstance(create_text_model(), openai_adapter.OpenAITextModel)
        with patch.dict(os.environ, {"LLM_PROVIDER": TEST_KEY}):
            status, stdout, stderr = self.run_cli()
        self.assertEqual((status, stdout), (1, ""))
        self.assertIn("Set LLM_PROVIDER to openai or deepseek", stderr)
        self.assertNotIn(TEST_KEY, stderr)
        self.urlopen.assert_not_called()
        self.openai_urlopen.assert_not_called()
