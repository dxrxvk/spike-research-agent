"""Check every case's labels by code search, with no model.

    uv run python -m evals.verify

For each case: every anchor pattern must be in its file, and every `absent` pattern must
not be. A paired case therefore proves its own labels: the same pattern is found at the
version expected to be go and missing at the version expected to be no-go."""

import sys

from .cases import checkout, load_cases


def count(repo, anchor: dict) -> int:
    path = repo / anchor["path"]
    if not path.is_file():
        return 0
    return sum(anchor["pattern"] in line for line in path.read_text(errors="replace").splitlines())


def main() -> int:
    bad = 0
    for case in load_cases():
        try:
            repo = checkout(case)
        except Exception as e:  # noqa: BLE001
            detail = getattr(e, "stderr", "") or str(e)
            print(f"FAIL  {case['id']}: checkout failed: {detail.strip()[:200]}")
            bad += 1
            continue
        if repo is None:
            print(f"skip  {case['id']}: {case['repo']} is not on this machine")
            continue
        problems = [f"missing `{a['pattern']}` in {a['path']}"
                    for a in case.get("anchors", []) if count(repo, a) == 0]
        problems += [f"found `{a['pattern']}` in {a['path']} but it should be absent"
                     for a in case.get("absent", []) if count(repo, a) > 0]
        bad += bool(problems)
        print(f"{'FAIL' if problems else 'ok  '}  {case['id']:44} {case['expected_call']:11} "
              + "; ".join(problems))
    print(f"\n{bad} case(s) failed" if bad else "\nall labels check out")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
