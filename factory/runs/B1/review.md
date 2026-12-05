# B1 review

Written by the reviewer stage on 5 Dec 2026. The reviewer saw the ticket and the diff, not the plan.

## Verdict
APPROVE. The diff does what B1 asks, touches only `src/bugloc/agent.py` and a new test file, and has no blocking bug. Two prompt risks are for the gate to settle.

## Findings
No blocking findings. Non-blocking, most serious first:

1. `src/bugloc/agent.py:25`: the last sentence may cancel the change on the targets. "Move a called file above its caller only when you have read the line in it that is wrong; otherwise keep the caller first." If the agent spends its 10 tool calls in the module the report talks about and only skims the called module, the rule tells it to keep the caller first, which is the baseline behaviour. It is what protects baseline-right cases. Only the gate can say whether the targets turn.
2. `src/bugloc/agent.py:19-22,30`: the produces or passes-along split is required for every candidate, but not every report describes faulty behaviour (a missing type annotation, a missing feature, a deprecation warning). The model must force a label and rank by it. Two ranking criteria now coexist: "most likely first" and "the file that produces the faulty behaviour first". A regression risk for baseline-right cases of that kind.
3. `tests/test_bugloc.py:23`: `test_locate_keeps_the_answers_order_and_leaves_origin_out` passes on the base branch too. It guards `locate`, and is not a test of the change. The other three fail on base.

Specific checks:
- `ollama` path and the fallback in `run_read_agent`: not broken. A local model that drops the new field causes a retry or an error row, never a silent wrong answer. Untested on Ollama.
- Prompt self-consistency: no outright contradiction; the tensions are findings 1 and 2.
- Other consumers: unaffected. `locate` is called by `src/bugloc/cli.py` and `bugloc_evals/run.py`, which read only `Located`.
- Search behaviour unchanged. No protected file touched. Nothing aimed at an eval case.
- `uv run pytest -q`: 77 passed. No model calls in the new tests.

## Outside the ticket
None.
