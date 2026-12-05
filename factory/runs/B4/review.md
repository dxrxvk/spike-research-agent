# B4 review

Written by the reviewer stage on 5 Dec 2026. The reviewer saw the ticket and the diff, not the plan.

## Verdict
APPROVE: the diff does what B4 asks, touches no protected path, and the new tests fail on the old code and pass on the new. Two low-severity behaviour changes are noted, neither a gate risk that can be built from realistic model output.

## Findings
1. `src/bugloc/agent.py:32` (low): names starting with `..` or three or more dots are no longer cleaned to a real file. `../top.py` used to become `top.py`; it is now kept and rejected as outside the repo. An ellipsis-style prefix such as `.../pkg/a.py` used to become `pkg/a.py`; it now keeps its dots and is not a file. If such a name is first, it costs a second agent run; if second or third, it is dropped. Keeping `..` is arguably more correct, but the ticket only talks about dot-leading folders, so it is a change the ticket does not name. A gate risk only if a baseline run answered in one of these shapes, which is unlikely given the prompt asks for paths as `list_dir` shows them.
2. `src/bugloc/agent.py:53` with `:63-67` (low): a name that leaves the repo and comes back in, such as `../repo/pkg/a.py`, is now accepted as written and not made canonical, so it would miss the answer key with no second ask. The old code was wrong on this input too, differently. The same pass-through already existed for `github/../pkg/a.py`.

Old against new on 83 inputs: dot-leading folders and files are now kept (better); `.env` is rejected both ways; `..` and ellipsis prefixes are kept instead of stripped (finding 1); bare `.`, `..` and `...` are no longer emptied but are still rejected by the file check. Everything else is identical: plain relative paths, `./`, repeated `./`, leading `/`, backticks, line suffixes, whitespace, empty strings.

Regex edge cases behave as the code comment says. Only `split_valid` calls `norm`; the CLI and the runner see it through `Located.files`. No answer-key path is in a dot-leading folder.

Tests: 101 passed in the worktree. Against the old code, 7 of the new tests fail. Gaps, none blocking: no test for `.`, `..` or `./.` reaching the file check; none for `.../x.py` or the `../repo/pkg/a.py` shape.

## Outside the ticket
The `..` change in finding 1 follows from the ticket's wording but is not called out in it. Leading `/` and repeated `./` are still stripped, which keeps today's behaviour. No protected file touched. Nothing aimed at an eval case.
