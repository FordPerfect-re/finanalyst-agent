"""Select the Agent orchestration without importing LangGraph for the baseline."""

from .agent_loop import run_agent

HARNESSES = ("baseline", "langgraph", "pev", "pev-assisted")


def get_agent_runner(harness: str):
    if harness == "baseline":
        return run_agent
    if harness == "langgraph":
        from .langgraph_harness import run_langgraph_agent

        return run_langgraph_agent
    if harness == "pev":
        from .pev_harness import run_pev_agent

        return run_pev_agent
    if harness == "pev-assisted":
        from .pev_harness import run_assisted_pev_agent

        return run_assisted_pev_agent
    raise ValueError(f"Unknown Agent harness: {harness}")
