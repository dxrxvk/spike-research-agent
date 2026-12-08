# Plan for B8: the answer is cut off when the reasoning quotes code containing a double quote

Written by the factory-planner agent on 8 Dec.

## Cause

Confirmed: the cut-off is in the model's output, not in our parsing.

- `src/bugloc/agent.py:35-38` declares `reasoning`, `files`, `function` in that order. `harness.py:54` sends it via `ProviderStrategy`, and the traces show the model emitting the keys in that order.
- The planner read the 9 LangSmith traces (`ticket:B5`, `case:click-3019`, 16 final answers). 12 of 16 have `reasoning` ending at `echo(text.rstrip(`. All but one are valid JSON with `stop=end_turn`: the model writes a bare `"` for the quoted code, which closes the string, and the rest of its prose lands in `files` (`[]`, `['...']`, prose fragments, even `'files": ["src/click/termui.py"], ...'`). Pydantic parses that faithfully.
- One answer (8 Dec, repeat 2) ran to `max_tokens` (31,537 chars, invalid JSON), which explains that run's 62.9s and 3 attempts.
- Saved results match: `gate-20261207-164318.jsonl` has `files: []` on repeats 2 and 3; earlier runs are 15 of 15 right, with one second ask in the baseline.
- The second ask is not a cure: 4 of 7 second asks and retries were cut off at the same place. Repeat 2 (`files: []`) never asked again because of `agent.py:80`.

Not confirmed (needs a model call): that Anthropic emits keys in schema order once the order changes. It is only observed for the current order.

## Change

`src/bugloc/agent.py`, class `Localisation` only: move `reasoning` below `function`, so the order is `files`, `function`, `reasoning`. Field text unchanged. Nothing else.

Why: with reasoning last, a stray quote can only cut the reasoning; files and function are already written, and nothing but `}` can follow, which also removes the runaway.

Rejected:
- Second ask on empty `files`: misses the prose-fragment form, and the second ask is cut off more often than not.
- "Do not quote code" instruction: changes every case's prompt, and is a request, not a guarantee.
- Salvaging paths from fragments in code: guesswork.

## Unit tests

In `tests/test_bugloc.py`:
1. `test_reasoning_is_the_last_field`: `list(Localisation.model_json_schema()["properties"]) == ["files", "function", "reasoning"]`. Fails before.
2. `test_quote_in_reasoning_cannot_reach_files`: a test helper writes the fields in schema order, puts the reasoning in unescaped, ends that string at its first `"`, and fills later fields from the leftover text as the traces show. Reasoning `... echo(text.rstrip(" "), nl=False)`, files `["src/click/termui.py"]`. Assert parsed `files` and `function` are intact. Fails before. This models the provider; say so in the docstring.
3. `test_cut_off_reasoning_still_parses`: `model_validate_json` on the after-shape text ending `"reasoning": "... echo(text.rstrip("}`. Passes before and after (guard).

## Expected result

`click-3019`: right on 3 of 3, `attempts` 1. No other case should turn wrong from parsing, since `locate()` is untouched. Solid cases could move only if answering before the written reasoning changes the model's choice; thinking blocks are on in every trace, so little movement is expected.

To show the fix, for the user to approve (about 3 cents each): `uv run python -m bugloc_evals.run --profile anthropic --case click-3019 --repeat 10`.
- Before (optional, the 9 traces already show it): about 7 of 10 first answers cut off, 6 to 9 right, most with `attempts` 2 or more.
- After: 10 of 10 right, all `attempts` 1, and traces showing `files` first.

## Risks

Every case sees the new field order, so the gate is the real check for regressions; if key order does not follow the schema, the fix does nothing and the after-run will show it. Reasoning text is still truncated in `bugloc run` output (`cli.py:40`); the ticket does not ask for that.

## Amendment after the user read the plan (8 Dec)
- The focused check is added as a step of the line, after review and before the gate: run
  `click-3019` 10 times on the ticket's code (`--case click-3019 --repeat 10`, about 3 cents)
  and save the results as `factory/runs/B8/focus-click-3019.jsonl`.
- It is a report, not a gate. If the file list is still cut off, the fix's assumption (the
  model writes the fields in schema order) is false: stop before the gate and report.
