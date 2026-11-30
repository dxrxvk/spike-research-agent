from pydantic import BaseModel, Field

from ..config import model_for
from ..state import Claim, Evidence, SpikeState, Verdict
from .merge import consolidate


def make_call(claims: list[Claim], evidence: list[Evidence]) -> str:
    """The call is a rule, so the exact-match eval measures evidence, not model mood.

    An approved claim with no evidence counts as unclear. Unapproved claims are ignored, and
    so are doc-decision claims: those are flags for the reader (see doc_flags).
    """
    by_claim = consolidate(evidence)
    checked = [c for c in claims if c.approved and not c.doc_decision]
    results = {c.id: by_claim.get(c.id, "unclear") for c in checked}
    if any(results[c.id] == "fails" and c.critical for c in checked):
        return "no-go"
    if any(r in ("fails", "unclear") for r in results.values()):
        return "needs-first"
    return "go"


def doc_flags(claims: list[Claim], evidence: list[Evidence]) -> tuple[list[str], list[str]]:
    """(documented decisions the idea reverses, places where docs and code disagree)."""
    by_claim = consolidate(evidence)
    conflicts = [f"reverses a documented decision: {c.text} ({c.doc_ref})"
                 for c in claims if c.doc_decision and by_claim.get(c.id) == "fails"]
    refs = {c.id: c.doc_ref for c in claims}
    mismatches = [f"docs and code disagree: {e.doc_mismatch} ({refs.get(e.claim_id) or e.claim_id})"
                  for e in evidence if e.doc_mismatch]
    return conflicts, mismatches


class WriteUp(BaseModel):
    reasons: list[str] = Field(description="Why the call came out this way, each citing evidence like [c2]")
    gaps: list[str] = Field(description="What this run could not check, most important first")
    next_experiment: str = Field(description="The cheapest next step that would change or confirm the call")


SYSTEM = """You write up a verdict that has already been decided by a rule. Do not argue
with the call. Explain it from the evidence, citing claim ids in brackets. List gaps: claims
left unclear, things only a spike or live run could prove, and anything dropped at approval.
Give one cheapest next experiment."""


def case_lines(hypothesis: str, call: str, claims: list[Claim], evidence: list[Evidence]) -> list[str]:
    """The run so far as prompt text: hypothesis, call, each claim with its evidence."""
    lines = [f"Hypothesis: {hypothesis}", f"Call: {call}", "", "Claims and evidence:"]
    for c in claims:
        ev = [e for e in evidence if e.claim_id == c.id]
        lines.append(f"[{c.id}] {'CRITICAL ' if c.critical else ''}{c.text}"
                     + ("" if c.approved else " (not approved, not checked)")
                     + (" (documented-decision flag: shown to the reader, not part of the call)"
                        if c.doc_decision else ""))
        lines += [f"    {e.result}: {e.proof}" for e in ev] or ["    no evidence"]
    return lines


def verdict(state: SpikeState) -> dict:
    claims, evidence = state["claims"], state.get("evidence", [])
    call = make_call(claims, evidence)
    lines = case_lines(state["hypothesis"], call, claims, evidence)
    llm = model_for("verdict").with_structured_output(WriteUp, method="json_schema")
    w: WriteUp = llm.invoke([("system", SYSTEM), ("user", "\n".join(lines))])
    conflicts, mismatches = doc_flags(claims, evidence)
    return {"verdict": Verdict(call=call, reasons=w.reasons, gaps=w.gaps,
                               next_experiment=w.next_experiment,
                               doc_conflicts=conflicts, doc_mismatches=mismatches)}
