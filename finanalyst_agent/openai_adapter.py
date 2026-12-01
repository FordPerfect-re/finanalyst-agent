"""OpenAI Responses API adapter for synchronous text generation."""

import os
from urllib.request import urlopen

from .llm import LLMError, ModelResponse
from .llm_http import parse_usage, post_json, validate_text_request


RESPONSES_URL = "https://api.openai.com/v1/responses"
DEFAULT_MODEL = "gpt-5-mini"

HTTP_ERRORS = {
    400: ("invalid_request", "OpenAI rejected the request. Check the model and input settings."),
    401: ("authentication", "OpenAI rejected the API key. Check OPENAI_API_KEY."),
    403: ("permission", "The OpenAI project or key lacks access to this request."),
    404: ("not_found", "The OpenAI resource was not found. Check the configured model and project access."),
    429: ("rate_limit_or_quota", "Check the OpenAI project's rate limits and API quota."),
}


class OpenAITextModel:
    def __init__(self, model: str | None = None, *, timeout: float = 30) -> None:
        configured_model = os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL
        self.model = configured_model if model is None else model.strip()
        self.timeout = timeout
        if not self.model:
            raise ValueError("The model name must not be blank.")

    def generate(self, prompt: str, *, max_output_tokens: int = 256) -> ModelResponse:
        validate_text_request(prompt, max_output_tokens)
        body = {
            "model": self.model,
            "input": prompt,
            "max_output_tokens": max_output_tokens,
            "store": False,
        }
        payload, request_id = post_json(
            RESPONSES_URL, body, api_key_var="OPENAI_API_KEY", provider="OpenAI",
            timeout=self.timeout, open_url=urlopen, http_errors=HTTP_ERRORS,
        )
        return _parse_response(payload, request_id)


def _parse_response(payload: object, request_id: str | None) -> ModelResponse:
    try:
        if not isinstance(payload, dict):
            raise ValueError
        model = payload["model"]
        if not isinstance(model, str) or not model.strip():
            raise ValueError
        usage = parse_usage(payload.get("usage"), input_field="input_tokens", output_field="output_tokens")
        status = payload["status"]
        if status == "incomplete":
            details = payload.get("incomplete_details")
            reason = details.get("reason") if isinstance(details, dict) else None
            message = "OpenAI returned an incomplete response."
            if reason == "max_output_tokens":
                message += " The output token limit was reached."
            elif reason == "content_filter":
                message += " Generation stopped due to content filtering."
            raise LLMError("incomplete_response", message, request_id=request_id, usage=usage)
        if status in ("failed", "cancelled", "queued", "in_progress"):
            raise LLMError(
                "unfinished_response", f"The OpenAI response status was {status}.",
                request_id=request_id, usage=usage,
            )
        if status != "completed":
            raise ValueError
        text = _parse_text(payload["output"])
    except (KeyError, ValueError):
        raise LLMError("invalid_response", "The OpenAI response has invalid fields.", request_id=request_id) from None

    if not text.strip():
        raise LLMError("no_text", "OpenAI returned no generated text.", request_id=request_id, usage=usage)
    return ModelResponse(text=text, model=model, usage=usage, request_id=request_id)


def _parse_text(output: object) -> str:
    if not isinstance(output, list):
        raise ValueError
    parts = []
    for item in output:
        if not isinstance(item, dict):
            raise ValueError
        if item["type"] != "message" or item.get("role") != "assistant":
            continue
        content = item["content"]
        if not isinstance(content, list):
            raise ValueError
        for part in content:
            if not isinstance(part, dict):
                raise ValueError
            if part["type"] == "output_text":
                text = part["text"]
                if not isinstance(text, str):
                    raise ValueError
                parts.append(text)
    return "".join(parts)
