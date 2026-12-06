"""The read-only agent harness: repo tools, a tool-call limit, a structured answer and one retry."""

import sys
import time
from collections.abc import Callable

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from .config import OLLAMA_CONTEXT, model_for, provider_for
from .tools import make_tools


ATTEMPTS = 2  # local models sometimes send malformed JSON or no result; one retry clears most


# Failures a second attempt cannot fix: the model server is down, the key is wrong, or the
# model is not installed.
_HOPELESS = {"ConnectionError", "ConnectError", "APIConnectionError", "AuthenticationError",
             "PermissionDeniedError", "NotFoundError"}


def _hopeless(e: Exception) -> bool:
    names = {c.__name__ for c in type(e).__mro__}
    return bool(names & _HOPELESS) or getattr(e, "status_code", None) in (401, 403, 404)


def with_retry[R](node: str, call: Callable[[], R]) -> tuple[R, int]:
    """Run one model step, once more if it fails. Returns (result, attempts used)."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return call(), attempt
        except Exception as e:  # noqa: BLE001 - any failure in these steps would end the whole run
            if attempt == ATTEMPTS or _hopeless(e):
                raise
            print(f"{node} attempt {attempt} failed ({type(e).__name__}: {str(e)[:200]}); retrying",
                  file=sys.stderr)
    raise AssertionError("unreachable")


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
    if provider_for(node) == "ollama":
        _warn_near_context(node, messages)
    tokens = sum(
        (m.usage_metadata or {}).get("total_tokens", 0)
        for m in messages
        if isinstance(m, AIMessage)
    )
    return result, tokens, seconds


def _warn_near_context(node: str, messages: list) -> None:
    """Ollama trims an over-long prompt without an error; make that visible."""
    peak = max(((m.usage_metadata or {}).get("input_tokens", 0)
                for m in messages if isinstance(m, AIMessage)), default=0)
    if peak >= 0.9 * OLLAMA_CONTEXT:
        print(f"warning: {node} prompt reached {peak} of {OLLAMA_CONTEXT} tokens; Ollama may have "
              "dropped the start of the conversation. Raise OLLAMA_CONTEXT or lower max_tool_calls.",
              file=sys.stderr)
