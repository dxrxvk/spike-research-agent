# Review of B8

Written by the factory-reviewer agent on 8 Dec. It saw the ticket and the diff only.

Verdict: APPROVE

## Verdict
The diff is one line of behaviour (moving `reasoning` to the end of `Localisation`) plus tests, and it is the right fix if the provider writes fields in schema order under constrained decoding, which the code path supports but nothing in the diff proves. No bugs, no protected paths touched and no eval-specific logic in `src/`; the findings are all minor and concern how much the tests actually show, and a side effect only the gate can measure.

## Findings

1. **Minor** — `tests/test_bugloc.py:176-193` and `:200-206`: `test_quote_in_reasoning_cannot_reach_files` tests its own helper, not the fault. `as_the_provider_writes_it` is a hand-written simulation of the provider, so the test reduces to "reasoning is declared last", which `test_reasoning_is_the_last_field` already asserts. The simulation also disagrees with the recorded failure: on base code it gives `function == ' "), nl=False)'`, while the three `click-3019` rows in `factory/runs/B5/gate-20261207-164318.jsonl` all have `"function": "prompt"` intact. The docstring's "the way the model provider was seen to write it" is therefore inaccurate. The test is not evidence that the fix works against the real provider.
2. **Minor** — `tests/test_bugloc.py:209-215`: `test_cut_off_reasoning_still_parses` passes without the change. It shows neither the fault nor the fix.
3. **Minor** — `src/bugloc/agent.py:36-38`: the fix rests on two unverified assumptions. One: the provider emits properties in declared order (the request carries the order `files, function, reasoning`; whether the model honours it is untested). Two: after the early-closed reasoning string the output is still valid JSON, which holds only under grammar-constrained output (the Anthropic `ProviderStrategy` path at `src/bugloc/harness.py:54`). If the output is not constrained, the run errors instead of returning empty files. The gate cannot show the fix either, since `click-3019` was 3 of 3 on the baseline and the fault is intermittent. A trace check on a run where the reasoning does quote `rstrip(" ")` is the only real proof.
4. **Minor** — `src/bugloc/agent.py:36-38`: the model now commits to `files` and `function` before writing its reasoning, on every case. Reasoning-first worked as think-before-answer inside the structured answer. On the Anthropic profile, `effort: medium` thinking probably covers it; on Ollama models with thinking off nothing does. A case right on every baseline repeat could turn wrong because the file is named before the evidence is weighed. Only the gate can settle this.
5. **Minor** — local-model path (`src/bugloc/harness.py:54` `ToolStrategy`, and the fallback at `:64-68`): not fixed, not made worse. The ticket's "must survive whatever the reasoning contains" is met only for the constrained Anthropic path.
6. **Minor** — the reasoning itself is still cut off. `src/bugloc/cli.py:40` will print reasoning ending at `echo(text.rstrip(`. Within the ticket, but the title symptom is still partly visible to users.

Checked and clean: protected paths (only `src/bugloc/agent.py` and `tests/test_bugloc.py` changed); nothing in `src/` refers to any case; callers read fields by name; `uv run pytest -q` gives 62 passed with no model calls.

## Outside the ticket
None.

## Note from the line
The builder's report says that, while checking its work after the commit, it ran a `grep` over `bugloc_evals/`, which scans `heldout.json`. It reports that no lines from that file were printed.
