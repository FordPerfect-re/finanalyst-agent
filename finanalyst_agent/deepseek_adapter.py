"""DeepSeek Chat Completions API adapter for synchronous text generation."""

import os
from urllib.request import urlopen

from .llm import AssistantTurn, LLMError, ModelResponse, TokenUsage, ToolCall, ToolDefinition, ToolRequest, ToolResult
from .llm_http import parse_usage, post_json, validate_text_request


CHAT_COMPLETIONS_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-flash"

HTTP_ERRORS = {
    400: ("invalid_request", "DeepSeek rejected the request. Check the model and input settings."),
    401: ("authentication", "DeepSeek rejected the API key. Check DEEPSEEK_API_KEY."),
    402: ("insufficient_balance", "The DeepSeek account has insufficient API balance."),
    403: ("permission", "The DeepSeek account or key lacks access to this request."),
    404: ("not_found", "The DeepSeek resource was not found. Check the configured model."),
    422: ("invalid_request", "DeepSeek rejected the request parameters. Check the model and input settings."),
    429: ("rate_limit_or_quota", "Check the DeepSeek account's API rate and concurrency limits."),
}

FINISH_ERRORS = {
    "length": ("incomplete_response", "The DeepSeek output token limit was reached."),
    "content_filter": ("incomplete_response", "DeepSeek generation stopped due to content filtering."),
    "tool_calls": ("no_text", "DeepSeek returned a tool call for a text-only request."),
    "insufficient_system_resource": ("unfinished_response", "DeepSeek stopped due to insufficient resources."),
    "aborted": ("unfinished_response", "DeepSeek generation was interrupted."),
}


class DeepSeekTextModel:
    def __init__(self, model: str | None = None, *, timeout: float = 30) -> None:
        configured_model = os.getenv("DEEPSEEK_MODEL", "").strip() or DEFAULT_MODEL
        self.model = configured_model if model is None else model.strip()
        self.timeout = timeout
        if not self.model:
            raise ValueError("The model name must not be blank.")

    def generate(self, prompt: str, *, max_output_tokens: int = 256) -> ModelResponse:
        validate_text_request(prompt, max_output_tokens)
        payload, request_id = self._complete([{"role": "user", "content": prompt}], max_output_tokens)
        return _parse_response(payload, request_id)

    def request_tool(self, prompt: str, tools: tuple[ToolDefinition, ...]) -> ToolRequest:
        validate_text_request(prompt, 256)
        payload, request_id = self._complete(
            [{"role": "user", "content": prompt}], 256,
            tools=_tool_definitions(tools), tool_choice="required",
        )
        turn = _parse_turn(payload, request_id)
        if not turn.calls:
            raise LLMError("tool_call_required", "DeepSeek did not request a tool.", request_id=request_id, usage=turn.usage)
        if len(turn.calls) != 1:
            raise LLMError(
                "invalid_response", "DeepSeek must return one well-formed function call.",
                request_id=request_id, usage=turn.usage,
            )
        return ToolRequest(turn.calls[0], turn.text, turn.model, turn.usage, request_id)

    def finish_tool(self, prompt: str, request: ToolRequest, result: ToolResult) -> ModelResponse:
        call = request.call
        if result.call_id != call.id:
            raise ValueError("The tool result does not match the requested call ID.")
        turn = AssistantTurn(request.text, (call,), request.model, request.usage, request.request_id)
        messages = _conversation_messages(prompt, (turn, result))
        payload, request_id = self._complete(messages, 512, tool_choice="none")
        return _parse_response(payload, request_id)

    def next_turn(
        self, prompt: str, history: tuple[AssistantTurn | ToolResult, ...], tools: tuple[ToolDefinition, ...],
    ) -> AssistantTurn:
        max_output_tokens = 8192
        validate_text_request(prompt, max_output_tokens)
        tool_options = {"tools": _tool_definitions(tools), "tool_choice": "auto"} if tools else {}
        payload, request_id = self._complete(
            _conversation_messages(prompt, history), max_output_tokens,
            thinking={"type": "enabled"}, reasoning_effort="low",
            **tool_options,
        )
        return _parse_turn(payload, request_id)

    def plan_json(self, prompt: str) -> AssistantTurn:
        validate_text_request(prompt, 512)
        payload, request_id = self._complete(
            [{"role": "user", "content": prompt}], 512, response_format={"type": "json_object"},
        )
        return _parse_turn(payload, request_id)

    def _complete(self, messages, max_output_tokens, **options):
        body = {
            "model": self.model,
            "messages": messages,
            "thinking": {"type": "disabled"},
            "max_tokens": max_output_tokens,
            "stream": False,
            **options,
        }
        return post_json(
            CHAT_COMPLETIONS_URL, body, api_key_var="DEEPSEEK_API_KEY", provider="DeepSeek",
            timeout=self.timeout, open_url=urlopen, http_errors=HTTP_ERRORS,
        )


def _tool_definitions(tools: tuple[ToolDefinition, ...]) -> list[dict]:
    return [{"type": "function", "function": {
        "name": tool.name, "description": tool.description, "parameters": tool.parameters,
    }} for tool in tools]


def _conversation_messages(prompt: str, history: tuple[AssistantTurn | ToolResult, ...]) -> list[dict]:
    messages = [{"role": "user", "content": prompt}]
    for entry in history:
        if isinstance(entry, ToolResult):
            messages.append({"role": "tool", "tool_call_id": entry.call_id, "content": entry.content})
        else:
            message = {"role": "assistant", "content": entry.text, "tool_calls": [{
                "id": call.id, "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            } for call in entry.calls]}
            if entry.reasoning_content is not None:
                message["reasoning_content"] = entry.reasoning_content
            messages.append(message)
    return messages


def _read_call(call: dict) -> ToolCall:
    call_id, name, arguments = call["id"], call["function"]["name"], call["function"]["arguments"]
    if call["type"] != "function" or not all(isinstance(value, str) for value in (call_id, name, arguments)):
        raise ValueError
    if not call_id.strip() or not name.strip():
        raise ValueError
    return ToolCall(call_id, name, arguments)


def _parse_turn(payload: object, request_id: str | None) -> AssistantTurn:
    model, usage, choice = _read_choice(payload, request_id)
    if choice["finish_reason"] != "tool_calls":
        text = _read_text(choice, usage, request_id)
        return AssistantTurn(text, (), model, usage, request_id)
    try:
        message = choice["message"]
        calls = message["tool_calls"]
        if not isinstance(calls, list) or not calls:
            raise ValueError
        content = message.get("content")
        reasoning = message.get("reasoning_content")
        if content is not None and not isinstance(content, str):
            raise ValueError
        if reasoning is not None and not isinstance(reasoning, str):
            raise ValueError
        parsed = tuple(_read_call(call) for call in calls)
    except (KeyError, TypeError, ValueError):
        raise LLMError("invalid_response", "DeepSeek returned malformed tool calls.", request_id=request_id, usage=usage) from None
    return AssistantTurn(content, parsed, model, usage, request_id, reasoning)


def _read_choice(payload: object, request_id: str | None) -> tuple[str, TokenUsage | None, dict]:
    usage = None
    try:
        if not isinstance(payload, dict):
            raise ValueError
        model = payload["model"]
        choices = payload["choices"]
        if not isinstance(model, str) or not model.strip() or not isinstance(choices, list):
            raise ValueError
        usage = parse_usage(payload.get("usage"), input_field="prompt_tokens", output_field="completion_tokens")
        if not choices:
            raise LLMError("no_text", "DeepSeek returned no generated text.", request_id=request_id, usage=usage)

        choice = choices[0]
        if not isinstance(choice, dict):
            raise ValueError
        if not isinstance(choice["finish_reason"], str):
            raise ValueError
        return model, usage, choice
    except (KeyError, ValueError):
        raise LLMError("invalid_response", "The DeepSeek response has invalid fields.", request_id=request_id, usage=usage) from None


def _parse_response(payload: object, request_id: str | None) -> ModelResponse:
    model, usage, choice = _read_choice(payload, request_id)
    return ModelResponse(_read_text(choice, usage, request_id), model, usage, request_id)


def _read_text(choice: dict, usage: TokenUsage | None, request_id: str | None) -> str:
    finish_reason = choice["finish_reason"]
    try:
        if finish_reason in FINISH_ERRORS:
            kind, message = FINISH_ERRORS[finish_reason]
            raise LLMError(kind, message, request_id=request_id, usage=usage)
        message = choice["message"]
        if finish_reason != "stop" or not isinstance(message, dict):
            raise ValueError
        text = message["content"]
        if text is not None and not isinstance(text, str):
            raise ValueError
    except (KeyError, ValueError):
        raise LLMError("invalid_response", "The DeepSeek response has invalid fields.", request_id=request_id, usage=usage) from None

    if not text or not text.strip():
        raise LLMError("no_text", "DeepSeek returned no generated text.", request_id=request_id, usage=usage)
    return text
