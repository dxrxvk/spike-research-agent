"""Build a ticket's pull request description from its run record. Plain code: no model writes it.

    uv run python -m factory.pr --ticket B2 [--heldout factory/runs/B2/heldout.jsonl]

Reads the ticket from factory/backlog.yaml and, from factory/runs/<ticket>/, the approved plan,
the gate entry in status.json and the review. Writes factory/runs/<ticket>/pr.md and prints
the title on the first line of output and `baseline: replace` or `baseline: keep` on the second. The line manager passes that file to `gh pr create`.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from . import compare
from .gate import HERE, ROOT, backlog

FOOTER = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"


def find_ticket(ticket_id: str) -> dict:
    b = backlog()
    for t in [*b.get("tickets", []), *b.get("closed", [])]:
        if isinstance(t, dict) and t.get("id") == ticket_id:
            return t
    raise SystemExit(f"No ticket {ticket_id!r} under tickets or closed in factory/backlog.yaml")


def section(markdown: str, heading: str) -> str:
    """The text under a `## heading` line, up to the next `## ` heading. Empty if absent."""
    m = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
    return m.group(1).strip() if m else ""


def last_stage(status: dict, name: str) -> dict | None:
    stages = [s for s in status.get("stages", []) if s.get("stage") == name]
    return stages[-1] if stages else None


def baseline_moves(gate: dict) -> bool:
    """A passing run becomes the baseline only when it scores at least as high as the current
    one. A run that passes inside the allowance but scores lower leaves the bar where it is,
    so a string of tickets cannot walk the baseline down."""
    return gate["new"]["score"] >= gate["baseline"]["score"] - 1e-9


def one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def render(ticket: dict, status: dict, plan: str, review: str, gate_cfg: dict,
           heldout: tuple[dict, dict] | None = None) -> tuple[str, str]:
    """(title, body) for the pull request. Raises if the ticket has no passed gate."""
    gate = last_stage(status, "gate")
    if not gate or not gate.get("passed"):
        raise SystemExit(f"{ticket['id']} has no passed gate in its status; a failed ticket gets no pull request")
    reviewed = last_stage(status, "review")
    if not reviewed or not reviewed.get("passed"):
        raise SystemExit(f"{ticket['id']} has no approved review in its status; no pull request without one")
    if not section(plan, "Change") or not section(review, "Verdict"):
        raise SystemExit(f"{ticket['id']}: plan.md needs a Change section and review.md a Verdict section")
    metric, price = gate_cfg["metric"], gate_cfg.get("price_per_mtok")
    targets = gate.get("targets") or []
    m = re.search(r"--profile\s+(\S+)", gate_cfg.get("run", ""))
    profile = f" on the `{m.group(1)}` profile" if m else ""
    out = [f"## Ticket {ticket['id']}: {ticket['title']}", ""]
    if ticket.get("change"):
        out += [one_line(ticket["change"]), ""]
    if ticket.get("evidence"):
        out += [f"**Evidence:** {one_line(ticket['evidence'])}", ""]
    out += [f"**Targets:** {', '.join(f'`{t}`' for t in targets) if targets else 'none named'}", "",
            "## Gate: PASS", "",
            f"Every bug case with repeats{profile}, compared case by case with the baseline. "
            "Scored by plain code.", "",
            compare.table(gate["baseline"], gate["new"], metric, price), ""]
    changed = gate.get("changed") or []
    out += ["Cases that changed:", *[f"- {c}" for c in changed], ""] if changed else ["No case changed status.", ""]
    if heldout:
        out += ["## Held-back cases (report only)", "",
                "Cases no ticket has used. Nothing passes or fails on this table.", "",
                compare.table(heldout[0], heldout[1], metric, price), ""]
    change = section(plan, "Change")
    if change:
        out += ["## Plan, as approved", "", change, ""]
    verdict, findings = section(review, "Verdict"), section(review, "Findings")
    if verdict or findings:
        out += ["## Review", "", "By a reviewer agent that saw the ticket and the diff, not the plan.", ""]
        out += [verdict, ""] if verdict else []
        out += [findings, ""] if findings else []
    out += ["## What merging does", "",
            "- Adds the code change and its unit tests.",
            ("- Makes this gate run the new baseline in `factory/baseline/`; the previous one is kept beside it."
             if baseline_moves(gate) else
             f"- Leaves the baseline as it is. This run scored {gate['new']['score']:.0%} against "
             f"{gate['baseline']['score']:.0%}, inside the allowance, and the higher bar is kept."),
            f"- Adds the run record in `factory/runs/{ticket['id']}/` (plan, review, gate results, status).", "",
            f"Traces of the gate run are in LangSmith under the tag `ticket:{ticket['id']}`.", "", FOOTER]
    return f"{ticket['id']}: {ticket['title']}", "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="factory.pr")
    p.add_argument("--ticket", required=True)
    p.add_argument("--heldout", type=Path, help="held-back results for this ticket, to include as a report")
    a = p.parse_args(argv)
    run = HERE / "runs" / a.ticket
    missing = [n for n in ("status.json", "plan.md", "review.md") if not (run / n).exists()]
    if missing:
        raise SystemExit(f"{run.relative_to(ROOT)} is missing {', '.join(missing)}")
    read = lambda name: (run / name).read_text()  # noqa: E731
    gate_cfg = backlog()["gate"]
    held = None
    if a.heldout:
        base = ROOT / "factory" / "baseline" / "bugloc-anthropic-heldout.jsonl"
        held = (compare.summarise(compare.load(base), gate_cfg["metric"]),
                compare.summarise(compare.load(a.heldout), gate_cfg["metric"]))
    title, body = render(find_ticket(a.ticket), json.loads(read("status.json")), read("plan.md"),
                         read("review.md"), gate_cfg, held)
    (run / "pr.md").write_text(body)
    print(title)
    print("baseline: replace" if baseline_moves(last_stage(json.loads(read("status.json")), "gate")) else "baseline: keep")
    print(f"description written to {(run / 'pr.md').relative_to(ROOT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
