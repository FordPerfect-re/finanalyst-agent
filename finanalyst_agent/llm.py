"""Provider-independent interface for a single text generation request."""

import os
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class ModelResponse:
    text: str
    model: str
    usage: TokenUsage | None = None
    request_id: str | None = None


class TextModel(Protocol):
    def generate(self, prompt: str, *, max_output_tokens: int = 256) -> ModelResponse:
        """Generate text synchronously or raise LLMError on a provider failure."""
        ...


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, object]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ToolRequest:
    call: ToolCall
    text: str | None
    model: str
    usage: TokenUsage | None
    request_id: str | None


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    error: str | None = None
    detail_code: str | None = None


class ToolCallingModel(Protocol):
    def request_tool(self, prompt: str, tools: tuple[ToolDefinition, ...]) -> ToolRequest:
        ...

    def finish_tool(self, prompt: str, request: ToolRequest, result: ToolResult) -> ModelResponse:
        ...


@dataclass(frozen=True)
class AssistantTurn:
    text: str | None
    calls: tuple[ToolCall, ...]
    model: str
    usage: TokenUsage | None = None
    request_id: str | None = None
    reasoning_content: str | None = field(default=None, repr=False)


class MultiTurnToolCallingModel(ToolCallingModel, Protocol):
    def next_turn(
        self, prompt: str, history: tuple[AssistantTurn | ToolResult, ...], tools: tuple[ToolDefinition, ...],
    ) -> AssistantTurn:
        ...


class LLMError(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        http_status: int | None = None,
        request_id: str | None = None,
        usage: TokenUsage | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.http_status = http_status
        self.request_id = request_id
        self.usage = usage
        self.retry_after = retry_after


def create_text_model() -> TextModel:
    """Select the text model adapter from LLM_PROVIDER."""
    provider = os.getenv("LLM_PROVIDER", "").strip().lower() or "openai"
    if provider == "openai":
        from .openai_adapter import OpenAITextModel

        return OpenAITextModel()
    if provider == "deepseek":
        from .deepseek_adapter import DeepSeekTextModel

        return DeepSeekTextModel()
    raise LLMError("configuration", "Set LLM_PROVIDER to openai or deepseek.")
