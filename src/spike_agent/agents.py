"""Shared helper for the tool-using nodes (map_repo, read_check, later red_team)."""

import time

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from .config import model_for, provider_for
from .tools import make_tools


def run_read_agent[T: BaseModel](
    node: str, repo_path: str, system: str, task: str, schema: type[T], max_tool_calls: int
) -> tuple[T, int, float]:
    """Run a read-only agent over the repo and return (structured result, tokens, seconds)."""
    agent = create_agent(
        model_for(node),
        tools=make_tools(repo_path),
        system_prompt=system,
        # Ollama drops its native JSON format once tools are bound, so return the result as a tool call.
        response_format=(
            ToolStrategy(schema) if provider_for(node) == "ollama" else ProviderStrategy(schema)
        ),
        middleware=[ToolCallLimitMiddleware(run_limit=max_tool_calls, exit_behavior="continue")],
    )
    t0 = time.monotonic()
    out = agent.invoke({"messages": [("user", task)]}, {"recursion_limit": 4 * max_tool_calls + 10})
    messages = out["messages"]
    result = out.get("structured_response")
    if result is None:
        # Local models often answer in prose instead of calling the result tool; convert the answer.
        parsed = (
            model_for(node)
            .with_structured_output(schema, method="json_schema", include_raw=True)
            .invoke([*messages, ("user", "Return your findings in the required format.")])
        )
        result = parsed["parsed"]
        messages = [*messages, parsed["raw"]]
        if result is None:
            raise ValueError(f"{node}: model did not return a valid {schema.__name__}")
    seconds = time.monotonic() - t0
    tokens = sum(
        (m.usage_metadata or {}).get("total_tokens", 0)
        for m in messages
        if isinstance(m, AIMessage)
    )
    return result, tokens, seconds
