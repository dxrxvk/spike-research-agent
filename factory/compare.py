"""Compare two results files and apply the pass rule. Plain code: no model judges anything.

    uv run python -m factory.compare BASELINE NEW --metric hit1 [--band 0.05] [--min-error-drop 5]

A results file is JSON lines, one run per line. `--metric` names a true/false field
(`hit1` for the bug trial, `call_match` for the spike evals); its score is the share of
runs where it is true. A run counts as errored when its `error` field is non-empty.

Pass rule: errored runs fall by at least --min-error-drop (default 0, so they must not
rise), and the score is not below the baseline by more than --band.
Exit code 0 on pass, 1 on fail.
"""
import argparse
import json
import sys
from pathlib import Path


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def summarise(rows: list[dict], metric: str) -> dict:
    cases: dict[str, list[bool]] = {}
    for r in rows:
        cases.setdefault(r["case"], []).append(bool(r.get(metric)))
    seconds = [r["seconds"] for r in rows if isinstance(r.get("seconds"), (int, float))]
    return {
        "runs": len(rows),
        "errors": sum(bool(r.get("error")) for r in rows),
        "score": sum(bool(r.get(metric)) for r in rows) / len(rows) if rows else 0.0,
        # a case is steady when every repeat gave the same outcome on the metric
        "steady_cases": sum(len(set(v)) == 1 for v in cases.values()),
        "cases": len(cases),
        "mean_seconds": sum(seconds) / len(seconds) if seconds else None,
    }


def verdict(base: dict, new: dict, band: float = 0.0, min_error_drop: int = 0) -> list[str]:
    """Reasons the pass rule fails; an empty list is a pass."""
    reasons = []
    if new["runs"] == 0:
        reasons.append("the new results file has no runs")
    if new["errors"] > base["errors"] - min_error_drop:
        need = f"at most {base['errors'] - min_error_drop}" if min_error_drop else "no more than the baseline"
        reasons.append(f"errored runs: {new['errors']} (baseline {base['errors']}, needed {need})")
    if new["score"] < base["score"] - band - 1e-9:
        reasons.append(f"score fell from {base['score']:.0%} to {new['score']:.0%} (allowed drop {band:.0%})")
    return reasons


def table(base: dict, new: dict, metric: str) -> str:
    def cell(key: str, s: dict) -> str:
        v = s[key]
        if key == "score":
            return f"{v:.0%}"
        if key == "steady_cases":
            return f"{v} of {s['cases']}"
        if key == "mean_seconds":
            return "-" if v is None else f"{v:.0f}s"
        return str(v)
    rows = [("runs", "Runs"), ("errors", "Errored runs"), ("score", f"Score ({metric})"),
            ("steady_cases", "Cases where repeats agree"), ("mean_seconds", "Mean time per run")]
    lines = ["| Measure | Baseline | New |", "|---|---|---|"]
    lines += [f"| {label} | {cell(k, base)} | {cell(k, new)} |" for k, label in rows]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="factory.compare")
    p.add_argument("baseline", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--metric", required=True)
    p.add_argument("--band", type=float, default=0.0, help="allowed drop in score, e.g. 0.05")
    p.add_argument("--min-error-drop", type=int, default=0, help="errored runs must fall by at least this many")
    a = p.parse_args(argv)
    base, new = summarise(load(a.baseline), a.metric), summarise(load(a.new), a.metric)
    print(table(base, new, a.metric))
    reasons = verdict(base, new, a.band, a.min_error_drop)
    print("\nPASS" if not reasons else "\nFAIL\n" + "\n".join(f"- {r}" for r in reasons))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main())
