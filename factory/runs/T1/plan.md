# T1 plan: stop at the tool-call limit and ask for an answer

Written by the planner stage on 3 Dec 2026. Nothing was run; the test design is untested.

## Cause
- `src/spike_agent/agents.py:56` builds `ToolCallLimitMiddleware(run_limit=max_tool_calls, exit_behavior="continue")`. In the installed LangChain 1.5.2, "continue" only answers each over-limit call with an error `ToolMessage` and returns no `jump_to` (`langchain/agents/middleware/tool_call_limit.py:466-471`).
- With no jump, the loop edge sends control back to the model (`langchain/agents/factory.py:2040-2042`). A model that keeps asking for tools loops until the recursion limit.
- `agents.py:59` sets `recursion_limit = 4 * max_tool_calls + 10`, which is 50 for both bugloc (`trial/bugloc/run.py:16`) and read_check (`src/spike_agent/nodes/read_check.py:24`). `GraphRecursionError` is raised inside `agent.invoke`, so the fallback at `agents.py:62-72` is never reached.
- `with_retry` (`agents.py:31-41`) repeats the whole run once, and it fails the same way.
- Evidence from `factory/baseline/bugloc-ollama.jsonl`: 30 rows, 11 errored, of which 7 are `GraphRecursionError` and 4 are `ValueError: read_check: model did not return a valid Localisation`.
- The `ValueError` rows are a different path: the agent ended without a structured response and the fallback parse returned `None` (`agents.py:71-72`). This ticket does not address that.

## Change
`src/spike_agent/agents.py` only:
- Line 56: change `exit_behavior="continue"` to `exit_behavior="end"`.
- Add a one-line comment above it: at the limit the loop stops and the fallback below asks for the answer.
- Leave `recursion_limit` (line 59) and the fallback (lines 62-72) unchanged.

Why "end" does what the ticket asks (`tool_call_limit.py:422-464`):
- On the first over-limit call it returns `jump_to: "end"`, an error `ToolMessage` for every call in that batch, and a closing `AIMessage`.
- `out["structured_response"]` is then `None`, so the existing fallback runs on a valid message history.
- If the over-limit batch contains the result tool call, the model node has already set `structured_response` (`factory.py:1310-1331`) and it survives the jump.
- The injected `AIMessage` has no `usage_metadata`; the token sum at `agents.py:76-80` already handles that.

Do not use "error": it raises `ToolCallLimitExceededError` and discards the messages the fallback needs.

## Unit tests
Add to `tests/test_core.py`, with no model calls:
1. `test_read_agent_stops_at_tool_limit_and_asks_for_answer`: a fake chat model that always asks for `list_dir`; `run_read_agent(..., max_tool_calls=2)` must not raise, must return the fallback's object, must call the model exactly 3 times, and the fallback input must end with the "Tool call limit reached" message followed by the "Return your findings in the required format." turn.
2. `test_read_agent_returns_result_tool_call_without_fallback`: the fake's first reply calls the result tool; the parsed object is returned and the fallback is not invoked.

## Expected result
- The 7 `GraphRecursionError` rows go to zero.
- Errored runs must fall from 11 to 6 or fewer to meet `min_error_drop: 5`.
- `hit1` (13 of 30 in the baseline) should hold or rise.
- Time per errored case should drop.

## Risks
- The pass rule may not be met by this change alone. Runs that used to hit the recursion limit now depend on the fallback, and the trial log shows that fallback failing in about 10 attempts. Some of the 7 rows may turn into `ValueError` instead of successes.
- "end" drops a whole parallel batch: if one call in a batch is over the limit, the in-limit calls in that batch are not run either (`tool_call_limit.py:423-440`), so `map_repo` (limit 30) and `read_check` can lose a final read or two.
- The Anthropic path is unchecked: the fallback after a forced stop under `ProviderStrategy` was not examined.

## Verified vs assumed
- Verified by reading code: the middleware arguments and recursion formula; the "continue", "end" and "error" behaviour in LangChain 1.5.2; the edge routing; that the result tool call still exits the loop when over the limit; the three callers and their limits; the error counts.
- Assumed: the fake-model test design works against `create_agent`; the `ToolStrategy` tool is named after the schema class; the fallback succeeds often enough on stopped runs; the `ValueError` rows come from the fallback parse on long histories.
