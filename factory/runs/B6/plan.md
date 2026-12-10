## Cause
The bug is real and reproduced on the unchanged code (Python 3.13.14), using a throwaway script and temp repo outside the checkout.
- `grep` checks only its `path` argument with `resolve()` (`src/bugloc/tools.py:77`). The files it then walks are filtered only by link name, `f.name.startswith(".env")` (`tools.py:84`), and read at `tools.py:87` with no check on where they really point.
- `_walk` yields anything `is_file()` accepts, which follows file symlinks (`tools.py:28-32`).
- Observed with `grep TOKEN` from the repo root: `link.txt:1: TOKEN=outside-leak` (link to a file outside the repo) and `notes.txt:1: TOKEN=env-leak` (link to the repo's `.env`). `read_file` on the same two paths returns `error: ... is outside the repo` and `error: ... may hold secrets`.
- Not leaking today: a symlinked directory pointing outside the repo (Python 3.13's `rglob` does not descend into directory links, and `requires-python` is `>=3.13`), a broken link (skipped), and `path` itself being a bad link (already refused at line 77).

## Change
`/Users/dhruvkumar/Documents/spike-research-agent/src/bugloc/tools.py` only, inside the `for f in files:` loop of `grep` (after the existing glob and name filter at line 84, before the read at line 86):
- Call `resolve(repo, str(f.relative_to(repo)))` in a `try`; on `PathEscape`, `continue`. No message, no hit.
- Keep the existing `f.name.startswith(".env")` filter as is, so `.env.example` stays unsearched as today (`resolve()` alone would allow it).
- Keep reading `f` and printing `f.relative_to(repo)`, so hit paths are unchanged. Do not touch `_walk`, `resolve`, `read_file` or `list_dir`.

## Unit tests
Add to `/Users/dhruvkumar/Documents/spike-research-agent/tests/test_harness.py` (no model calls, `tmp_path` only). Put the "outside" file in a sibling directory of the repo directory, not inside it.
1. `test_grep_skips_symlink_to_file_outside_repo`: link `repo/link.txt` to `outside/secret.txt` holding `TOKEN=outside-leak`; `grep TOKEN` must not contain `outside-leak`. Fails today.
2. `test_grep_skips_symlink_to_secrets_file`: link `repo/notes.txt` to `repo/.env`; `grep SECRET` must not contain `hunter2` and must equal `no matches`. Fails today.
3. `test_grep_still_searches_ordinary_files_and_in_repo_links`: with both bad links present plus `repo/alias.py` linked to `app/models.py`, `grep arrived` returns exactly `alias.py:2: arrived = None\napp/models.py:2: arrived = None`. Passes before and after; it guards against over-skipping.
Skip the symlink tests with `pytest.mark.skipif` where `os.symlink` is unavailable.

## Expected result
No target cases (`targets: []`). Tests 1 and 2 go from fail to pass; the gate should show no case moving.
I scanned all 42 eval checkouts in `.bugloc/eval-repos` for the ids in `bugloc_evals/cases.json`. They contain 16 symlinks (pydantic `CONTRIBUTING.md` and `tests/pydantic_core`, pylint `tests/functional/s/symlink/_binding/*`). All point inside their repo and none to a secrets file, so `resolve()` accepts every one and grep output on these repos is byte-for-byte the same. The two flask `tests/test_apps/.env` files are already skipped by name. Any gate movement is therefore chance, within the 0.03 band.

## Risks
- One extra `resolve()` call per searched file: a small slowdown on large repos, no change in output.
- If a builder "simplifies" by skipping all symlinks instead, pydantic and pylint grep results change; the plan forbids that.

## Decisions for the user
Each has a recommended default that the plan above already follows.
1. Symlink to another ordinary file inside the repo: keep searching it (recommended). It matches `read_file`, and it leaves the 16 eval-repo links untouched. The cost is the existing duplicate hit under both names.
2. Symlinked directories met during the walk: no change (recommended). They are not descended on Python 3.13+, so there is no leak; in-repo ones like pydantic's `tests/pydantic_core` stay unsearched from the root, as today. No test is planned for this; say if you want one pinning the outside-directory case.
3. `path` argument itself a symlink: no change (recommended). Bad links already return an error, good ones are searched. The ticket's "no error" applies to files met during the walk; an explicit bad `path` still returns `error: ...`, as `read_file` does.
4. Printed path of a hit: keep the link's path during a walk (recommended, unchanged output). Existing oddity left alone: when `path` is itself a link, hits print the target's path (`grep path=alias.py` prints `pkg/real.py:1`).
5. `.env.example`: stays skipped by grep although `read_file` can read it (recommended, "ordinary files as before"). Aligning the two would be a separate ticket.

Not touched: anything in `factory/protected.txt`. `bugloc_evals/heldout.json` was not opened or searched.
