import json
import re

from pydantic import BaseModel, Field

from ..agents import with_retry
from ..config import model_for
from ..state import Claim, SpikeState


class DraftClaim(BaseModel):
    text: str = Field(description="One statement that reading the code can prove true or false")
    source: str = Field(description="The exact words of the hypothesis or RFC this claim comes from")
    critical: bool = Field(description="True if the idea fails as stated when this claim fails")


class DraftClaims(BaseModel):
    claims: list[DraftClaim] = Field(min_length=1, max_length=6)


SYSTEM = """You turn an idea about a codebase into 3 to 6 claims. A checker will settle each
one by reading the code. It cannot run tests or commands.

Say what the idea NEEDS from the code, not how you guess the code is written. The checker
finds the exact code; your job is to say what must be true.
Bad:  "Booking has a BooleanField named is_confirmed."   (guesses a name; fails if the
       field is called something else, even though the idea is fine)
Bad:  "The status constants are defined in models.py lines 149-153."   (guesses lines)
Bad:  "admin.py registers an admin action that serves the CSV."   (guesses the mechanism)
Good: "A booking records whether it has been confirmed."
Good: "The organiser can reach the guest list download from the admin site."

Never give line numbers. Name a file, model, field, function or route only if it appears
in the repo map, and only when the idea itself is about that thing. Never invent a name,
path or test.

Phrase every claim so that it holding supports the idea. A claim that fails should mean
the idea is in trouble. Never write a claim that describes why the idea would fail.
Bad:  "Booking has no field that identifies an event."   (true means the idea fails)
Good: "A booking can record which of several events it belongs to."

Only write claims that reading files can settle. Nothing about running tests or commands.
Bad:  "Running the test suite passes with no code changes."
Good: "A test covers the guest list download."

Bad:  "The design is sound."        (nothing could settle it)
Bad:  "QR check-in is feasible."     (restates the idea)

Include the hidden assumptions the idea depends on, not only what it says outright.
Mark a claim critical when the idea, as stated, cannot work if the claim fails. At least
one claim must be critical. Quote the source words exactly."""

# A claim about running a test suite or a command line. The checker only reads, so it could
# never settle one. Kept narrow on purpose: "a test checks the value is passed on" and
# "the runner can run a command" are ordinary claims and must survive.
_RUNNER = r"(?:uv|python3?|pytest|tox|detox|make|npm|yarn|\./manage\.py|manage\.py)"
_RUNS = re.compile(
    rf"\b(?:run|runs|running|execut(?:e|es|ed|ing))\s+(?:[\w’']+\s+){{0,3}}?"
    rf"(?:`{_RUNNER}\b[^`]*`|{_RUNNER}\b|tests\b|test suite\b|test command\b)"
    r"|\b(?:tests|test suite|pytest)\s+(?:still\s+|all\s+)?(?:pass|passes|succeeds?)\b"
    r"|\bpass(?:es)?\s+all\s+(?:[\w‑-]+\s+)?tests\b", re.I)


def tidy(drafts: list[DraftClaim]) -> tuple[list[DraftClaim], list[str]]:
    """Enforce in code the two rules the model breaks most: no run-the-tests claims, and at
    least one critical claim (without one, a no-go is impossible).
    Returns (claims kept, text of the claims dropped)."""
    kept = [d for d in drafts if not _RUNS.search(d.text)] or drafts[:1]
    dropped = [d.text for d in drafts if d not in kept]
    if not any(d.critical for d in kept):
        first = kept[0]
        kept[0] = first.model_copy(update={
            "critical": True,
            "source": f"{first.source} [marked critical in code: the model marked none]"})
    return kept, dropped


def _must(out: DraftClaims | None) -> DraftClaims:
    if out is None:
        raise ValueError("extract_claims: model did not return valid claims")
    return out


def extract_claims(state: SpikeState) -> dict:
    llm = model_for("extract_claims").with_structured_output(DraftClaims, method="json_schema")
    out, _ = with_retry("extract_claims", lambda: _must(llm.invoke([
        ("system", SYSTEM),
        ("user", f"Idea:\n{state['hypothesis']}\n\n"
                 f"Repo map:\n{json.dumps(state['repo_map'], indent=1)}"),
    ])))
    kept, dropped = tidy(out.claims)
    claims = [
        Claim(id=f"c{i}", text=d.text, source=d.source, critical=d.critical)
        for i, d in enumerate(kept, 1)
    ]
    return {"claims": claims, "dropped_claims": dropped}
