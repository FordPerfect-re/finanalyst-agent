"""HTTP and token accounting shared by the text model adapters."""

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPResponse
from ssl import SSLCertVerificationError
from urllib.error import HTTPError, URLError
from urllib.request import Request

from .llm import LLMError, TokenUsage


def validate_text_request(prompt: str, max_output_tokens: int) -> None:
    if not prompt.strip():
        raise ValueError("The prompt must not be blank.")
    if type(max_output_tokens) is not int or max_output_tokens < 1:
        raise ValueError("max_output_tokens must be a positive integer.")


def post_json(
    url: str,
    body: dict[str, object],
    *,
    api_key_var: str,
    provider: str,
    timeout: float,
    open_url: Callable[..., HTTPResponse],
    http_errors: dict[int, tuple[str, str]],
) -> tuple[object, str | None]:
    key = os.getenv(api_key_var, "").strip()
    if not key:
        raise LLMError("configuration", f"Set the {api_key_var} environment variable.")
    if any(not "!" <= character <= "~" for character in key):
        raise LLMError("configuration", f"{api_key_var} contains invalid characters.")

    request = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    request.add_unredirected_header("Authorization", f"Bearer {key}")

    request_id = None
    try:
        with open_url(request, timeout=timeout) as response:
            request_id = response.headers.get("x-request-id")
            return json.load(response), request_id
    except HTTPError as error:
        with error:
            request_id = error.headers.get("x-request-id") if error.headers else None
            retry_after = _retry_after(error.headers.get("Retry-After")) if error.headers else None
            kind, message = http_errors.get(error.code, ("http_error", f"The {provider} API request failed."))
            raise LLMError(kind, message, http_status=error.code, request_id=request_id, retry_after=retry_after) from None
    except (OSError, HTTPException) as error:
        reason = error.reason if isinstance(error, URLError) else error
        if isinstance(reason, TimeoutError):
            raise LLMError("timeout", f"The {provider} API request timed out.", request_id=request_id) from None
        if isinstance(reason, SSLCertVerificationError):
            raise LLMError("tls_verification", f"Could not verify the {provider} API certificate.", request_id=request_id) from None
        raise LLMError("connection", f"Could not communicate with the {provider} API.", request_id=request_id) from None
    except (ValueError, RecursionError):
        raise LLMError("invalid_response", f"{provider} returned invalid JSON.", request_id=request_id) from None


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    try:
        if value.isascii() and value.isdecimal():
            return float(int(value))
        at = parsedate_to_datetime(value)
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        return max(0.0, (at - datetime.now(UTC)).total_seconds())
    except (ValueError, OverflowError):
        return None


def parse_usage(usage: object, *, input_field: str, output_field: str) -> TokenUsage | None:
    if usage is None:
        return None
    if not isinstance(usage, dict):
        raise ValueError
    fields = (usage[input_field], usage[output_field], usage["total_tokens"])
    if any(type(value) is not int or value < 0 for value in fields):
        raise ValueError
    return TokenUsage(*fields)
