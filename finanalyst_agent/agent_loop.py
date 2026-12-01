"""A bounded tool-calling loop with conversation state scoped to one task."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import uuid4

from .financial_tools import ToolRegistry
from .llm import AssistantTurn, LLMError, MultiTurnToolCallingModel, TokenUsage, ToolCall, ToolDefinition, ToolResult
from .task_coverage import TaskCoverage

DEFAULT_MAX_ROUNDS = 5
DEFAULT_MAX_TOOL_CALLS = 4
MAX_RETRIES_PER_ROUND = 2
MAX_RETRY_DELAY_SECONDS = 5.0


@dataclass(frozen=True)
class ModelRound:
    model: str | None
    usage: TokenUsage | None
    request_id: str | None


@dataclass(frozen=True)
class ModelAttempt:
    round_number: int
    attempt_number: int
    elapsed_seconds: float
    model: str | None
    usage: TokenUsage | None
    request_id: str | None
    error_code: str | None = None
    http_status: int | None = None
    retry_in_seconds: float | None = None
    request_attempted: bool = True


@dataclass(frozen=True)
class ToolExecution:
    call: ToolCall
    result: ToolResult
    round_number: int
    elapsed_seconds: float

    @property
    def error_code(self) -> str | None:
        if self.result.call_id != self.call.id:
            return "call_id_mismatch"
        return self.result.error


@dataclass(frozen=True)
class VerificationRecord:
    status: str
    checks: int
    corrections: int
    issues: tuple[str, ...]


@dataclass(frozen=True)
class AgentResult:
    termination: str
    text: str | None
    rounds: tuple[ModelRound, ...]
    executions: tuple[ToolExecution, ...]
    attempts: tuple[ModelAttempt, ...]
    run_id: str
    started_at: datetime
    ended_at: datetime
    elapsed_seconds: float
    configured_model: str | None
    max_rounds: int
    max_model_requests: int
    max_tool_calls: int
    error: str | None = None
    verification: VerificationRecord | None = None
    planning: dict | None = None
    coverage: TaskCoverage | None = None

    @property
    def status(self) -> str:
        if self.termination == "completed":
            return "completed"
        if self.verification is not None and "source_data" in self.verification.issues:
            return "failed"
        if any(execution.error_code is None for execution in self.executions):
            return "partial_success"
        return "failed"

    @property
    def task_status(self) -> str:
        if self.coverage is not None:
            if self.coverage.status == "partial":
                return "partial_success"
            if self.coverage.status == "incomplete":
                return "incomplete"
        return self.status

    @property
    def model_request_count(self) -> int:
        return sum(attempt.request_attempted for attempt in self.attempts)

    @property
    def requests_with_unknown_usage(self) -> int:
        return sum(attempt.request_attempted and attempt.usage is None for attempt in self.attempts)

    @property
    def usage(self) -> TokenUsage | None:
        usage = [attempt.usage for attempt in self.attempts if attempt.usage is not None]
        if not usage:
            return None
        return TokenUsage(
            sum(item.input_tokens for item in usage),
            sum(item.output_tokens for item in usage),
            sum(item.total_tokens for item in usage),
        )


@dataclass
class _RunState:
    configured_model: str | None
    max_rounds: int
    max_model_requests: int
    max_tool_calls: int
    run_id: str = field(default_factory=lambda: uuid4().hex)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_tick: float = field(default_factory=monotonic)
    history: list[AssistantTurn | ToolResult] = field(default_factory=list)
    rounds: list[ModelRound] = field(default_factory=list)
    attempts: list[ModelAttempt] = field(default_factory=list)
    executions: list[ToolExecution] = field(default_factory=list)
    seen_ids: set[str] = field(default_factory=set)

    @property
    def has_request_budget(self) -> bool:
        return len(self.attempts) < self.max_model_requests

    def finish(
        self, termination: str, text: str | None = None, error: str | None = None,
        *, verification: VerificationRecord | None = None, planning: dict | None = None,
    ) -> AgentResult:
        return AgentResult(
            termination, text, tuple(self.rounds), tuple(self.executions), tuple(self.attempts),
            self.run_id, self.started_at, datetime.now(UTC), _elapsed(self.started_tick), self.configured_model,
            self.max_rounds, self.max_model_requests, self.max_tool_calls, error, verification, planning,
        )


@dataclass(frozen=True)
class _Stop:
    termination: str
    text: str | None = None
    error: str | None = None


def _elapsed(start: float) -> float:
    return round(monotonic() - start, 6)


def configuration_failure(message: str) -> AgentResult:
    state = _RunState(None, DEFAULT_MAX_ROUNDS, DEFAULT_MAX_ROUNDS, DEFAULT_MAX_TOOL_CALLS)
    return state.finish("configuration_error", error=message)


def _retryable(error: LLMError) -> bool:
    return error.kind in ("connection", "timeout") or error.http_status in (429, 500, 502, 503, 504)


def _request_turn(
    model: MultiTurnToolCallingModel, registry_tools: tuple[ToolDefinition, ...],
    prompt: str, state: _RunState, round_number: int,
) -> AssistantTurn | _Stop:
    history = tuple(state.history)
    for attempt_number in range(1, MAX_RETRIES_PER_ROUND + 2):
        start = monotonic()
        try:
            turn = model.next_turn(prompt, history, registry_tools)
        except LLMError as error:
            elapsed = _elapsed(start)
            retryable = _retryable(error)
            budget_exhausted = len(state.attempts) + 1 >= state.max_model_requests
            delay = None
            if retryable and not budget_exhausted and attempt_number <= MAX_RETRIES_PER_ROUND:
                backoff = max(0.5 * 2 ** (attempt_number - 1), error.retry_after or 0.0)
                if backoff <= MAX_RETRY_DELAY_SECONDS:
                    delay = backoff
            state.attempts.append(ModelAttempt(
                round_number, attempt_number, elapsed, None, error.usage, error.request_id,
                error.kind, error.http_status, delay, error.kind != "configuration",
            ))
            if delay is not None:
                sleep(delay)
                continue
            state.rounds.append(ModelRound(None, error.usage, error.request_id))
            termination = "model_request_limit" if retryable and budget_exhausted else "model_error"
            return _Stop(termination, error=f"{error.kind}: {error}")

        state.attempts.append(ModelAttempt(
            round_number, attempt_number, _elapsed(start), turn.model, turn.usage, turn.request_id,
        ))
        state.rounds.append(ModelRound(turn.model, turn.usage, turn.request_id))
        return turn

    raise AssertionError("The final retry attempt must return a turn or termination.")


def _new_run_state(
    model: MultiTurnToolCallingModel, max_rounds: int, max_tool_calls: int, max_model_requests: int | None,
) -> _RunState:
    if type(max_rounds) is not int or max_rounds < 1:
        raise ValueError("The model round limit must be a positive integer.")
    if type(max_tool_calls) is not int or max_tool_calls < 0:
        raise ValueError("The tool call limit must be a nonnegative integer.")
    if max_model_requests is None:
        max_model_requests = max_rounds
    if type(max_model_requests) is not int or max_model_requests < 1:
        raise ValueError("The model request limit must be a positive integer.")

    return _RunState(getattr(model, "model", None), max_rounds, max_model_requests, max_tool_calls)


def _stop_after_turn(state: _RunState, turn: AssistantTurn, round_number: int) -> _Stop | None:
    if not turn.calls:
        return _Stop("completed", turn.text)
    if round_number == state.max_rounds:
        return _Stop("round_limit")
    if not state.has_request_budget:
        return _Stop("model_request_limit")
    if len(state.executions) + len(turn.calls) > state.max_tool_calls:
        return _Stop("tool_limit")
    call_ids = {call.id for call in turn.calls}
    if len(call_ids) != len(turn.calls) or call_ids & state.seen_ids or not all(call_ids):
        return _Stop("invalid_tool_call", error="Tool call IDs must be nonempty and unique within a task.")
    return None


def _execute_tools(
    registry: ToolRegistry, state: _RunState, turn: AssistantTurn, round_number: int,
) -> _Stop | None:
    state.seen_ids.update(call.id for call in turn.calls)
    state.history.append(turn)
    for call in turn.calls:
        execution = _execute_tool(registry, state, call, round_number)
        if execution.result.call_id != call.id:
            return _Stop("invalid_tool_call", error="The tool result does not match the requested call ID.")
        state.history.append(execution.result)
    return None


def _execute_tool(registry: ToolRegistry, state: _RunState, call: ToolCall, round_number: int) -> ToolExecution:
    start = monotonic()
    result = registry.execute(call)
    execution = ToolExecution(call, result, round_number, _elapsed(start))
    state.executions.append(execution)
    return execution


def run_agent(
    model: MultiTurnToolCallingModel, registry: ToolRegistry, prompt: str,
    *, max_rounds: int = DEFAULT_MAX_ROUNDS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_model_requests: int | None = None,
) -> AgentResult:
    state = _new_run_state(model, max_rounds, max_tool_calls, max_model_requests)
    tools = registry.definitions()

    for round_number in range(1, max_rounds + 1):
        turn = _request_turn(model, tools, prompt, state, round_number)
        if isinstance(turn, _Stop):
            stop = turn
        else:
            stop = _stop_after_turn(state, turn, round_number)
            if stop is None:
                stop = _execute_tools(registry, state, turn, round_number)
        if stop is not None:
            return state.finish(stop.termination, stop.text, stop.error)

    raise AssertionError("The last model round must terminate the Agent.")
