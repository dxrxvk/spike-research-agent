"""spike recheck --repo PATH --ideas DIR [--force]

Re-runs every saved idea (one .md file per idea in DIR) with all planned checks approved,
and reports verdicts that changed since the last recheck. An idea is skipped when neither
its text nor the files its last repo map named have changed; --force runs it anyway.

History is kept in this project at .spike/recheck/<repo name>.jsonl, never in the target
repo. Exits 1 when any verdict changed or any idea failed to reach a verdict, so a cron job
or CI step notices both."""

import hashlib
import json
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

HISTORY = ROOT / ".spike" / "recheck"
LINE_SUFFIX = re.compile(r":\d+(-\d+)?$")  # repo maps may cite "app/models.py:2"


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def head(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def load_last(path: Path) -> dict[str, dict]:
    """The latest run that reached a verdict, per idea."""
    last = {}
    if path.exists():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row.get("call"):
                last[row["idea"]] = row
    return last


def skip_reason(prev: dict | None, idea_hash: str, repo: Path) -> str | None:
    """Why the idea need not run again, or None to run it."""
    if prev is None or prev["idea_hash"] != idea_hash:
        return None
    files = sorted({LINE_SUFFIX.sub("", f) for f in prev.get("relevant_files", [])})
    if not files:
        return None  # nothing to compare against, so run it
    # 0: no change in those files; 1: changed; 128: the old commit is gone, so run it
    r = subprocess.run(["git", "-C", str(repo), "diff", "--quiet", prev["sha"], "HEAD", "--", *files],
                       capture_output=True)
    return f"its {len(files)} file(s) unchanged since {prev['sha'][:10]}" if r.returncode == 0 else None


def recheck(repo: Path, ideas: Path, force: bool, run) -> int:
    """`run(text, thread_id)` returns the run's final state values."""
    paths = sorted(ideas.glob("*.md"))
    if not paths:
        raise SystemExit(f"no .md ideas in {ideas}")
    HISTORY.mkdir(parents=True, exist_ok=True)
    hist = HISTORY / f"{repo.name}.jsonl"
    last, sha, flips, failed = load_last(hist), head(repo), [], []

    for p in paths:
        name, text = p.stem, p.read_text()
        h, prev = text_hash(text), last.get(p.stem)
        if not force and (why := skip_reason(prev, h, repo)):
            print(f"{name}: skipped, {why} (last call {prev['call']})")
            continue
        tid = f"recheck-{name}-{uuid.uuid4().hex[:8]}"
        error, values = None, {}
        try:
            values = run(text, tid)
        except Exception as e:  # noqa: BLE001 - one broken idea should not stop the rest
            error = f"{type(e).__name__}: {e}"[:300]
        v = values.get("verdict")
        row = {"idea": name, "idea_hash": h, "sha": values.get("git_sha", sha),
               "call": v.call if v else None, "reasons": v.reasons if v else [],
               "relevant_files": (values.get("repo_map") or {}).get("relevant_files", []),
               "thread": tid, "error": error, "at": datetime.now(timezone.utc).isoformat()}
        with hist.open("a") as f:
            f.write(json.dumps(row) + "\n")
        before = prev["call"] if prev else None
        if error or not v:
            failed.append(name)
            print(f"{name}: no verdict ({error or 'run ended early'}), thread {tid}")
        elif before and before != v.call:
            flips.append((name, before, v.call))
            print(f"{name}: CHANGED {before} -> {v.call}  (thread {tid})")
            print(*[f"    - {r}" for r in v.reasons], sep="\n")
        else:
            print(f"{name}: {v.call}" + ("" if before else " (first run)"))

    print(f"\n{len(flips)} verdict(s) changed, {len(failed)} idea(s) without a verdict. History: {hist}")
    return 1 if flips or failed else 0
