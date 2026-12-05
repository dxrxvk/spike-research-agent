"""Trial: can the local model name the file a bug fix touched, and does it agree with itself?

Runs each mined case several times with the existing read-only agent and scores by plain code.
Usage: uv run python -m trial.bugloc.run [--repeat 3] [--profile ollama] [--out FILE]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
MAX_TOOL_CALLS = 10

SYSTEM = """You locate the source file that must change to fix a reported bug. You can only read code.
Search the repo with the tools, then answer. List up to three files, most likely first, as paths
relative to the repo root exactly as list_dir shows them. Name source files, not tests or docs."""


class Localisation(BaseModel):
    reasoning: str = Field(description="What you read and why it points at these files, with path:line references")
    files: list[str] = Field(description="Up to three repo-relative paths, most likely first")
    function: str = Field(description="The function, method or class in the first file that needs the change")


def norm(path: str) -> str:
    return path.strip().strip("`").lstrip("./").split(":")[0]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--profile")
    p.add_argument("--case", action="append", help="case id; repeat the flag for several (default: all)")
    p.add_argument("--out", type=Path, help="results file to write (default: a dated file next to this script)")
    a = p.parse_args()
    if a.profile:
        os.environ["SPIKE_PROFILE"] = a.profile

    from evals.cases import checkout
    from spike_agent.agents import run_read_agent, with_retry
    from spike_agent.config import active_profile

    cases = json.loads((HERE / "cases.json").read_text())
    if a.case:
        if missing := set(a.case) - {c["id"] for c in cases}:
            raise SystemExit(f"No such case: {', '.join(sorted(missing))}")
        cases = [c for c in cases if c["id"] in a.case]
    out = a.out or HERE / f"results-{time.strftime('%Y%m%d-%H%M%S')}-{active_profile()}.jsonl"
    for case in cases:
        repo = checkout(case)
        task = f"Bug report: {case['title']}\n\n{case['body']}"
        for rep in range(1, a.repeat + 1):
            row = {"case": case["id"], "repeat": rep, "gold": case["gold"]}
            t0 = time.monotonic()
            try:
                (res, tokens, _), attempts = with_retry(f"bugloc {case['id']}", lambda: run_read_agent(
                    "read_check", str(repo), SYSTEM, task, Localisation, max_tool_calls=MAX_TOOL_CALLS))
                files = [norm(f) for f in res.files][:3]
                row |= {"files": files, "function": res.function, "tokens": tokens, "attempts": attempts,
                        "hit1": bool(files) and files[0] in case["gold"],
                        "hit3": any(f in case["gold"] for f in files)}
            except Exception as e:  # noqa: BLE001 - a failed run is a data point, not a reason to stop
                row |= {"error": f"{type(e).__name__}: {str(e)[:200]}", "files": [], "hit1": False, "hit3": False}
            row["seconds"] = round(time.monotonic() - t0, 1)
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{case['id']} #{rep}: hit1={row['hit1']} hit3={row['hit3']} {row['seconds']}s "
                  f"{row.get('files') or row.get('error')}", flush=True)
    print(f"results in {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
