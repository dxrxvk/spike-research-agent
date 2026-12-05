"""The factory's gate stages. Plain code: it runs commands and compares results files.

Run from the main checkout, pointing at the builder's worktree:

    uv run python -m factory.gate fast --ticket B1 --worktree .claude/worktrees/B1
    uv run python -m factory.gate gate --ticket B1 --worktree .claude/worktrees/B1

fast   seconds   unit tests, eval cases still valid, no protected file in the diff
gate   minutes   every bug case with repeats on Claude, compared case by case with the baseline

Each stage writes its log to factory/runs/<ticket>/logs/ and its outcome to
factory/runs/<ticket>/status.json. Exit code 0 on pass, 1 on fail.
The gate code and the baselines are read from this checkout, never from the worktree,
so a change under test cannot alter how it is judged.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import yaml

from . import compare

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "factory"
SHARED = (".spike", ".env")  # cached eval repos and settings, linked into the worktree


def backlog() -> dict:
    return yaml.safe_load((HERE / "backlog.yaml").read_text())


def ticket(ticket_id: str) -> dict:
    for t in backlog()["tickets"]:
        if t["id"] == ticket_id:
            return t
    raise SystemExit(f"No ticket {ticket_id!r} in factory/backlog.yaml")


def protected_patterns() -> list[str]:
    lines = (HERE / "protected.txt").read_text().splitlines()
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


def protected_hits(changed: list[str], patterns: list[str]) -> list[str]:
    """Changed paths that are off limits. A pattern ending in / covers everything under it."""
    return [c for c in changed
            if any(c.startswith(p) if p.endswith("/") else c == p for p in patterns)]


def changed_files(worktree: Path, base: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", f"{base}...HEAD"], cwd=worktree,
                         check=True, capture_output=True, text=True).stdout
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=worktree,
                           check=True, capture_output=True, text=True).stdout
    uncommitted = [line[3:].split(" -> ")[-1] for line in dirty.splitlines()]
    return sorted({*out.split(), *uncommitted} - set(SHARED))


def link_shared(worktree: Path) -> None:
    """Let the worktree reuse this checkout's eval repo clones and .env (both gitignored)."""
    for name in SHARED:
        src, dest = ROOT / name, worktree / name
        if src.exists() and not dest.exists() and not dest.is_symlink():
            dest.symlink_to(src)


def run_dir(ticket_id: str) -> Path:
    d = HERE / "runs" / ticket_id
    (d / "logs").mkdir(parents=True, exist_ok=True)
    return d


def record(ticket_id: str, stage: str, passed: bool, **extra) -> None:
    path = run_dir(ticket_id) / "status.json"
    status = json.loads(path.read_text()) if path.exists() else {"ticket": ticket_id, "stages": []}
    status["stages"].append({"stage": stage, "passed": passed,
                             "at": time.strftime("%Y-%m-%d %H:%M:%S"), **extra})
    path.write_text(json.dumps(status, indent=1) + "\n")


def step(name: str, cmd: list[str], cwd: Path, log: Path, ticket_id: str | None = None) -> bool:
    print(f"- {name}: {shlex.join(cmd)}", flush=True)
    env = {**os.environ, **({"FACTORY_TICKET": ticket_id} if ticket_id else {})}  # tags the traces
    with log.open("a") as f:
        f.write(f"\n$ {shlex.join(cmd)}\n")
        f.flush()
        code = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, env=env).returncode
    print(f"  {'ok' if code == 0 else f'FAILED (exit {code}), see {log.relative_to(ROOT)}'}", flush=True)
    return code == 0


def fast(ticket_id: str, worktree: Path, base: str) -> bool:
    log = run_dir(ticket_id) / "logs" / f"fast-{time.strftime('%H%M%S')}.log"
    link_shared(worktree)
    hits = protected_hits(changed_files(worktree, base), protected_patterns())
    print("- protected paths: " + ("ok" if not hits else "FAILED, the diff touches " + ", ".join(hits)))
    ok = not hits
    ok = ok and step("unit tests", ["uv", "run", "pytest", "-q"], worktree, log)
    ok = ok and step("bug cases", ["uv", "run", "python", "-m", "bugloc_evals.verify"], worktree, log)
    ok = ok and step("spike eval labels", ["uv", "run", "python", "-m", "evals.verify"], worktree, log)
    record(ticket_id, "fast", ok, protected_hits=hits, log=str(log.relative_to(ROOT)))
    return ok


def gate_run(ticket_id: str, worktree: Path) -> bool:
    t, g = ticket(ticket_id), backlog()["gate"]
    targets = t.get("targets", [])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = run_dir(ticket_id) / f"gate-{stamp}.jsonl"
    log = run_dir(ticket_id) / "logs" / f"gate-{stamp}.log"
    link_shared(worktree)
    ok = step("gate run", shlex.split(g["run"].format(out=out)), worktree, log, ticket_id)
    if not ok or not out.exists():
        record(ticket_id, "gate", False, reason="the run command failed or wrote no results",
               log=str(log.relative_to(ROOT)))
        return False
    base = compare.summarise(compare.load(ROOT / g["baseline"]), g["metric"])
    new = compare.summarise(compare.load(out), g["metric"])
    reasons = compare.verdict(base, new, g.get("band", 0.0), 0, targets)
    changed = compare.flips(base, new)
    print("\n" + compare.table(base, new, g["metric"], g.get("price_per_mtok")))
    print("\nCases that changed:\n" + "\n".join(f"- {c}" for c in changed) if changed else "\nNo case changed.")
    print("\nPASS" if not reasons else "\nFAIL\n" + "\n".join(f"- {r}" for r in reasons))
    slim = lambda s: {k: v for k, v in s.items() if k not in ("case_runs", "case_hits")}  # noqa: E731
    record(ticket_id, "gate", not reasons, baseline=slim(base), new=slim(new), targets=targets,
           changed=changed, reasons=reasons, results=str(out.relative_to(ROOT)),
           log=str(log.relative_to(ROOT)))
    return not reasons


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="factory.gate")
    p.add_argument("stage", choices=["fast", "gate"])
    p.add_argument("--ticket", required=True)
    p.add_argument("--worktree", required=True, type=Path)
    p.add_argument("--base", help="branch the ticket was cut from (default: backlog.yaml base_branch)")
    a = p.parse_args(argv)
    worktree = a.worktree.resolve()
    if not (worktree / ".git").exists():
        raise SystemExit(f"{worktree} is not a git worktree")
    if a.stage == "fast":
        ok = fast(a.ticket, worktree, a.base or backlog().get("base_branch", "main"))
    else:
        ok = gate_run(a.ticket, worktree)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
