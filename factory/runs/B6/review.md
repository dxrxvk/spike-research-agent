## Verdict
APPROVE: the diff closes both leaks named in the ticket, ordinary files are searched as before, and the new tests fail without the fix and pass with it.

## Findings
None blocking.

How I checked: I exported the branch to the scratchpad twice, once with `src/bugloc/tools.py` from `factory`, and ran `tests/test_harness.py` plus a probe script against both. Only `tests/test_harness.py` was run, not the whole suite.

- **Tests without the fix:** `test_grep_skips_symlink_to_file_outside_repo` and `test_grep_skips_symlink_to_secrets_file` fail.
- **Tests with the fix:** all three new tests pass. The third (`test_grep_still_searches_ordinary_files_and_in_repo_links`) also passes without the fix, which is right for a regression guard.
- **Unrelated failures in my copy:** two profile tests failed in both copies only because I did not export `models.yaml`; they are not caused by the diff.
- **Model calls:** none; the new tests use `tmp_path` only.
- **Probe, now blocked:** absolute and relative symlinks to an outside file, a chained link (`chain.txt -> notes.txt -> .env`), a link to `.env.local` from a subdirectory, a broken link, and a link loop back into the repo. All are skipped silently, with no error text.
- **Probe, unchanged:** `grep` with `path=` pointing straight at a bad link still returns the existing `error:` string from the root `resolve()` call. An in-repo link to an ordinary file is still searched.

Remaining ways content can still be reached. `resolve()` does not refuse any of these, so they are outside the ticket's wording ("skip any file that resolve() would refuse") and are not caused by the diff:

1. `src/bugloc/tools.py:17-24`: hard links are invisible to `resolve()`. In the probe, `hard.txt` hard-linked to `.env` and `hardout.txt` hard-linked to an outside file both returned their `SECRET_KEY` lines from `grep`.
2. `tools.py:22` and `tools.py:84`: the `.env` name check is case-sensitive, but the default macOS filesystem is not. `read_file(".ENV")` returned the contents of `.env`, and a file named `.ENV.bak` is both grepped and readable.
3. `tools.py:27-32` with `tools.py:88`: a symlink at the repo root pointing into a skipped directory is searched. `gitlink.txt -> .git/config` returned its line, because the walk filters `SKIP_DIRS` on the link's own path and `resolve()` allows anything inside the repo.
4. `tools.py:88-92`: the check resolves `f`, but the read then opens `f` again, not the resolved path. A link swapped between the two calls would be read. This only matters if the repo is being changed while it is searched; reading the path returned by `resolve()` would close it.

Items 1 to 3 are worth a follow-up ticket against `resolve()` itself.

## Outside the ticket
None. The diff touches only `src/bugloc/tools.py` (5 lines) and `tests/test_harness.py`. Nothing in `factory/protected.txt` is touched, and nothing refers to an eval case. `bugloc_evals/heldout.json` was not opened or searched.

APPROVED
