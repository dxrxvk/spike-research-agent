# B2 review

Written by the reviewer stage on 5 Dec 2026. The reviewer saw the ticket and the diff, not the plan.

## Verdict
CHANGES NEEDED: the code is correct and nothing breaks, but the reorder rule has an overlap and three uncovered cases that put the 27 stable cases at risk, and all are cheap to close before paying for a gate run.

## Findings
1. `src/bugloc/agent.py:32-35`: the two reorder branches overlap on the commonest ordinary case. Branch 1 moves the other file first if "the definition gives the wrong result for the input the report describes". Branch 2 keeps the first candidate if the caller "passes it wrong input". When a helper returns `None` or raises on an empty input and the real fix is a guard in the caller, both read as true, and branch 1 comes first. B1 showed this model follows ranking instructions literally, so a stable case of this shape can flip to the helper's file. It also pulls against "the source file that must change": the rule ranks by where the wrong value is produced, not where the fix belongs. Suggested fix: one tiebreak sentence, such as "move the definition's file first only if changing the definition alone would fix the report; if unsure, keep your order".
2. `agent.py:32-36` and `agent.py:50`: three situations have no branch, and the required `check` field has no honest value for them. Budget already spent: the model sees no counter, and an agent at 10 calls must still fill in a definition "as you read it", which invites an invented check. Definition not in the repo: the target's traceback is mostly frames from another package; a path there is rejected by the file check and triggers a second full agent run. Report is not a fault (a missing feature, a type annotation, a docs request): "the condition that should have prevented the fault" has no referent. Suggested fix: let `check` say "not done" with a reason, and state in the prompt that the order is then kept.
3. `agent.py:26-31`: the check follows callees only. A wrong value passed in by a caller in another file is never followed. It fits the target's shape and is narrower than the ticket text. Not a blocker for a one-target ticket.
4. `tests/test_bugloc.py:196`: `test_check_is_not_copied_into_located` passes without the change. `tests/test_bugloc.py:188` pins `MAX_TOOL_CALLS == 10`, so a later limit raise would fail it for no behavioural reason. No test checks that `locate()` passes `SYSTEM` or `MAX_TOOL_CALLS` to the harness.

Checks: the budget number is correct (10 calls run, the 11th is refused, tested with a fake model). Parallel calls count one each. The structured answer is not counted on the gate's profile. After the limit, 8 refused retries are tolerated and 12 raise an error, which would be an errored run. The local-model path, the fallback and the second ask all work with the required field. `check` is discarded, so only a trace can show whether the check was done. `uv run pytest -q`: 106 passed.

## Outside the ticket
None. No protected path touched. Nothing names a file, repo or issue from the eval cases.

## Expectation
A fair chance the target turns right. Less confidence that no stable case turns wrong, because of finding 1. Only the gate can show either.

---

# B2 review, second pass

Written by a fresh reviewer on 5 Dec 2026, after the builder applied the approved amendment.

## Verdict
APPROVE: the diff does what the ticket asks, both first-review concerns are closed well enough to go to the gate, and nothing found is wrong or likely to fail it.

## Findings
None blocking. Three residual risks, most serious first, all in `src/bugloc/agent.py`.

1. `:34-35`: the keep rule can swallow the reorder rule, which costs the target rather than the stable cases. "Or if a guard in the calling function would be the fix" is true of almost any helper bug, because a caller can always guard against a bad helper. The overlap is resolved by precedence: "only if ... alone" plus "If you are unsure, keep your order" always tips towards keeping. That protects the 27 stable cases. If the gate shows the target reading the right definition but not moving it first, this clause is the first thing to tighten.
2. `:27-31`: the check only walks from the first candidate down to something it calls. A fix that belongs in a caller in another module, or off that call path, is not reached.
3. `:36-37`: "the definition is not in this repo" can be concluded too early, after one grep that misses a class attribute, a property, an alias or a re-export. The outcome is the baseline answer, not a worse one.

Concern (a), the overlapping rules: closed in effect. The model now has one outcome for the caller-guard shape, which is to keep its order.
Concern (b), situations with no rule: closed. No calls left, definition outside the repo and not-a-fault all map to `not done`; no cross-file dependency maps to `none`.

Tests: 108 passed. Against the base code, 4 of the 6 new tests fail as they should; the other two are regression guards. No model calls.

## Outside the ticket
None. Only `src/bugloc/agent.py` and `tests/test_bugloc.py` change. No protected path. Nothing names a repo, issue or file from the eval cases.
