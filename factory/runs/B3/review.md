# B3 review

Written by the reviewer stage on 5 Dec 2026. The reviewer saw the ticket and the diff, not the plan.

## Verdict
APPROVE: the diff does what B3 asks, cannot change `files[0]` for an answer whose first name is a real file, and cannot raise or loop where the old code did not. The findings are minor and none blocks the gate.

Run by the reviewer: `uv run pytest -q` in the worktree (81 passed); the new tests against the `factory` version of `agent.py` (6 of 8 fail, as they should); a no-model probe of `split_valid` on about 25 edge-case names.

## Findings
1. `src/bugloc/agent.py:57`: real files under a dot-leading directory are rejected. `norm` does `lstrip("./")`, so `.github/scripts/release.py` becomes `github/scripts/release.py`, which is not a file. A second run is paid for, its note wrongly says the name is not a file, and the result is `files == []`. Scoring does not change (that answer was already a miss) but tokens double. The root cause is the existing `norm`; the diff makes it cost more.
2. `agent.py:58`: a file whose name starts with `.env`, and a symlink inside the repo that points outside it, are rejected with the same false note. The agent's own tools cannot read either, so this is unlikely in practice.
3. `agent.py:86-87`: the second answer replaces the first whenever it has any valid name, even if its own first name is junk. First `["$key", "pkg/b.py"]` then `["True", "pkg/c.py"]` gives `["pkg/c.py"]`, and `pkg/b.py` is lost. No test covers it.
4. `agent.py:89`: `function` and `reasoning` can describe a file that was dropped. The CLI prints them as if they belonged to the first file. The eval does not score `function`.
5. `agent.py:80-83`: when the second ask raises, its tokens and seconds are lost, so the eval row understates cost. `attempts` can now be 3.
6. `agent.py:75`: the three-file cap now applies after filtering, not before. `hit3` can only improve and `files[0]` is unchanged.

Other checks: answers whose names are all real files are unchanged; at most one extra agent run, never a raise or a loop; escapes, directories, empty strings and backslash separators are rejected; the second-ask wording leaks nothing; no protected file touched; nothing aimed at an eval case.

Branches with no test: an empty `files` list; a second answer with a junk first name and a valid later one; the second ask raising when the first answer had no valid name; `attempts == 3`; duplicate names; a symlink outside the repo, a `.env` name, a dot-leading directory, an absolute path.

## Outside the ticket
None.
