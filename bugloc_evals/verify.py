"""Check every bug case by code, with no model.

    uv run python -m bugloc_evals.verify [CASES_FILE ...]

With no argument it checks cases.json and heldout.json.

For each case: its id is unique, it has issue text, and every answer file exists in the repo
at the case's commit (the commit before the fix), so the agent could have found it."""
import sys
from pathlib import Path

from evals.cases import checkout

from .run import HERE, load_cases


def problems(case: dict, repo) -> list[str]:
    out = [f"answer file {g} does not exist at {case['ref'][:10]}"
           for g in case["gold"] if not (repo / g).is_file()]
    if not case["gold"]:
        out.append("no answer files")
    if len(case.get("body") or "") < 150:
        out.append("issue text is too short to be a fair case")
    return out


def main() -> int:
    paths = [Path(a) for a in sys.argv[1:]] or [HERE / "cases.json", HERE / "heldout.json"]
    cases, bad, seen = [c for path in paths if path.exists() for c in load_cases(path)], 0, set()
    for case in cases:
        try:
            repo = checkout(case)
        except Exception as e:  # noqa: BLE001
            detail = getattr(e, "stderr", "") or str(e)
            print(f"FAIL  {case['id']}: checkout failed: {detail.strip()[:200]}")
            bad += 1
            continue
        found = ["the repo is not on this machine"] if repo is None else problems(case, repo)
        if case["id"] in seen:
            found.append("duplicate case id")
        seen.add(case["id"])
        bad += bool(found)
        print(f"{'FAIL' if found else 'ok  '}  {case['id']:28} " + "; ".join(found))
    print(f"\n{bad} of {len(cases)} case(s) failed" if bad else f"\nall {len(cases)} cases check out")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
