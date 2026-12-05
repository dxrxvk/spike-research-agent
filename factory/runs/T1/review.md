# T1 review

Written by the reviewer stage on 3 Dec 2026. The reviewer saw the ticket and the diff, not the plan.

## Verdict
APPROVE: the one-line change does what T1 asks, and no blocking bugs were found.

## Findings
1. `src/spike_agent/agents.py:57` (low, not blocking): with `exit_behavior="end"`, a batch of parallel tool calls that straddles the limit runs none of its calls, including those still within budget. Example: `max_tool_calls=2` and a first turn with three `list_dir` calls runs zero tools, and the fallback is asked for an answer with no evidence read. A model at 29 of 30 that sends two reads loses the 30th. Before the change the in-budget calls ran, but the same input then ended in `GraphRecursionError`, so it is still a net improvement. A model that batches heavily could answer on less evidence; the bug trial will show whether it matters.
2. `tests/test_core.py:596` (informational): `test_read_agent_returns_result_tool_call_without_fallback` passes with and without the change. It guards the normal path and is not evidence for the fix.

Checks run with a fake model from a scratch script (nothing in the worktree changed):
- At the limit the loop ends and the fallback is called once.
- An answer on the turn after the limit still returns the structured result with no fallback.
- An answer batched with the last read at the limit also returns the result.
- With the old "continue" behaviour forced, the main new test fails with `GraphRecursionError`; it passes with the change.
- Both new tests make no model calls. `uv run pytest -q` gives 68 passed.
- No protected path touched: the diff is `src/spike_agent/agents.py` and `tests/test_core.py` only.

## Outside the ticket
None. The change also applies to `map_repo` and the bug trial runner, since both call `run_read_agent`.
