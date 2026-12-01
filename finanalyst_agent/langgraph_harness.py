"""Run the Agent contract as an in-memory LangGraph StateGraph."""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from .agent_loop import (
    DEFAULT_MAX_ROUNDS,
    DEFAULT_MAX_TOOL_CALLS,
    AgentResult,
    _RunState,
    _Stop,
    _execute_tools,
    _new_run_state,
    _request_turn,
    _stop_after_turn,
)
from .financial_tools import ToolRegistry
from .llm import AssistantTurn, MultiTurnToolCallingModel, ToolDefinition


class AgentGraphState(TypedDict):
    run: _RunState
    turn: NotRequired[AssistantTurn]
    stop: NotRequired[_Stop | None]


class _GraphOutput(TypedDict):
    result: AgentResult


@dataclass(frozen=True)
class _AgentContext:
    model: MultiTurnToolCallingModel
    registry: ToolRegistry
    tools: tuple[ToolDefinition, ...]
    prompt: str


def _model_node(state: AgentGraphState, runtime: Runtime[_AgentContext]) -> AgentGraphState:
    run = state["run"]
    context = runtime.context
    round_number = len(run.rounds) + 1
    turn = _request_turn(context.model, context.tools, context.prompt, run, round_number)
    if isinstance(turn, _Stop):
        return {"run": run, "stop": turn}
    return {"run": run, "turn": turn, "stop": _stop_after_turn(run, turn, round_number)}


def _tool_node(state: AgentGraphState, runtime: Runtime[_AgentContext]) -> AgentGraphState:
    run = state["run"]
    stop = _execute_tools(runtime.context.registry, run, state["turn"], len(run.rounds))
    return {"run": run, "stop": stop}


def _finalize_node(state: AgentGraphState) -> _GraphOutput:
    stop = state["stop"]
    assert stop is not None
    return {"result": state["run"].finish(stop.termination, stop.text, stop.error)}


def _after_model(state: AgentGraphState) -> Literal["tool_execution", "finalize"]:
    return "finalize" if state["stop"] is not None else "tool_execution"


def _after_tools(state: AgentGraphState) -> Literal["model", "finalize"]:
    return "finalize" if state["stop"] is not None else "model"


_GRAPH = (
    StateGraph(AgentGraphState, context_schema=_AgentContext, output_schema=_GraphOutput)
    .add_node("model", _model_node)
    .add_node("tool_execution", _tool_node)
    .add_node("finalize", _finalize_node)
    .add_edge(START, "model")
    .add_conditional_edges("model", _after_model)
    .add_conditional_edges("tool_execution", _after_tools)
    .add_edge("finalize", END)
    .compile()
)


def run_langgraph_agent(
    model: MultiTurnToolCallingModel, registry: ToolRegistry, prompt: str,
    *, max_rounds: int = DEFAULT_MAX_ROUNDS, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_model_requests: int | None = None,
) -> AgentResult:
    run = _new_run_state(model, max_rounds, max_tool_calls, max_model_requests)
    context = _AgentContext(model, registry, registry.definitions(), prompt)
    # Each model round can visit at most one tool node. Leave room for graph bookkeeping.
    recursion_limit = 2 * min(run.max_rounds, run.max_model_requests) + 3
    # Keep production payloads in memory even if LangSmith tracing is enabled in the environment.
    with tracing_context(enabled=False):
        output = _GRAPH.invoke({"run": run}, {"recursion_limit": recursion_limit}, context=context)
    return output["result"]
