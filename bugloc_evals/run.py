"""Run the bug localiser on the mined cases and score it. Plain code: no model judges anything.

    uv run python -m bugloc_evals.run [--repeat 3] [--profile anthropic] [--case ID] [--workers 3] [--out FILE]

A case gives the agent an issue's text and the repo at the commit before the fix. A run is a
hit when the first file it names is one the fix touched (`hit1`), or any of its three (`hit3`).
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_cases(path: Path | None = None) -> list[dict]:
    return json.loads((path or HERE / "cases.json").read_text())


def score(files: list[str], gold: list[str]) -> dict:
    return {"hit1": bool(files) and files[0] in gold, "hit3": any(f in gold for f in files)}


def traced(case: dict, rep: int):
    """`locate`, wrapped so each run is one named LangSmith trace when tracing is on.

    The trace is named after the case and repeat and tagged with the case, the profile and
    the factory ticket (FACTORY_TICKET, set by factory/gate.py). With tracing off this is
    just `locate`."""
    from bugloc.agent import locate
    from spike_agent.config import active_profile, tracing_on

    if not tracing_on():
        return locate
    from langsmith import traceable

    ticket = os.environ.get("FACTORY_TICKET")
    tags = ["bugloc", f"case:{case['id']}", f"profile:{active_profile()}",
            *([f"ticket:{ticket}"] if ticket else ["baseline"])]
    return traceable(name=f"bugloc:{case['id']}#{rep}", tags=tags,
                     metadata={"case": case["id"], "repeat": rep, "gold": case["gold"], "ticket": ticket})(locate)


def run_one(case: dict, repo: Path, rep: int) -> dict:
    row = {"case": case["id"], "repeat": rep, "gold": case["gold"]}
    t0 = time.monotonic()
    try:
        found = traced(case, rep)(str(repo), f"{case['title']}\n\n{case['body']}")
        row |= {"files": found.files, "function": found.function, "tokens": found.tokens,
                "attempts": found.attempts, **score(found.files, case["gold"])}
    except Exception as e:  # noqa: BLE001 - a failed run is a data point, not a reason to stop
        row |= {"error": f"{type(e).__name__}: {str(e)[:200]}", "files": [], "hit1": False, "hit3": False}
    row["seconds"] = round(time.monotonic() - t0, 1)
    return row


def main() -> int:
    p = argparse.ArgumentParser(prog="bugloc_evals.run")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--profile")
    p.add_argument("--case", action="append", help="case id; repeat the flag for several (default: all)")
    p.add_argument("--cases", type=Path, help="cases file (default: cases.json next to this script)")
    p.add_argument("--workers", type=int, default=1, help="runs in parallel; keep at 1 for a local model")
    p.add_argument("--out", type=Path, help="results file to write (default: a dated file under results/)")
    a = p.parse_args()
    if a.profile:
        os.environ["SPIKE_PROFILE"] = a.profile

    from evals.cases import checkout
    from spike_agent.config import active_profile, tracing_notice

    if notice := tracing_notice():
        print(notice, flush=True)

    cases = load_cases(a.cases)
    if a.case:
        if missing := set(a.case) - {c["id"] for c in cases}:
            raise SystemExit(f"No such case: {', '.join(sorted(missing))}")
        cases = [c for c in cases if c["id"] in a.case]
    out = a.out or HERE / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}-{active_profile()}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    jobs = []
    for case in cases:
        repo = checkout(case)  # sequential: clones must not race
        if repo is None:
            raise SystemExit(f"{case['id']}: repo {case['repo']} is not on this machine")
        jobs += [(case, repo, rep) for rep in range(1, a.repeat + 1)]

    lock = threading.Lock()

    def work(job) -> None:
        row = run_one(*job)
        with lock:
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{row['case']} #{row['repeat']}: hit1={row['hit1']} hit3={row['hit3']} {row['seconds']}s "
                  f"{row.get('files') or row.get('error')}", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as pool:
        list(pool.map(work, jobs))
    print(f"results in {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
