import json

from pydantic import BaseModel, Field

from ..config import model_for
from ..state import Claim, SpikeState
from .collect_docs import docs_block, ref


class DraftClaim(BaseModel):
    text: str = Field(description="One statement a file, a diff or a test result can prove true or false")
    source: str = Field(description="The exact words of the hypothesis or RFC this claim comes from")
    critical: bool = Field(description="True if the idea fails as stated when this claim fails")


class DraftClaims(BaseModel):
    claims: list[DraftClaim] = Field(min_length=1, max_length=6)


# TODO(week 1): replace these examples with claims from three past ideas.
SYSTEM = """You turn an idea about a codebase into 3 to 6 claims that can each be settled
by reading code, applying a small diff, or running tests.

Every claim must name something concrete: a model, field, function, route, config value
or test. A claim nobody could point to a file, diff or test result for is useless.

Bad:  "The design is sound."            (nothing could settle it)
Bad:  "QR check-in is feasible."         (restates the idea)
Good: "The Booking model has a field that uniquely identifies one booking and could be
       encoded in a QR code."
Good: "An existing field on Guest can record that the guest has arrived, without a
       migration."
Good: "The existing test suite passes with a new scan endpoint added to tickets/urls.py."

Only name files, models, fields, functions or routes that appear in the repo map. If the
idea depends on something the map does not show, describe it in plain terms ("Bookings
record which event they belong to") and leave finding the exact code to the checker.
Never invent a name, path or test.

Phrase every claim so that it holding supports the idea. A claim that fails should mean
the idea is in trouble.
Bad:  "Booking has a foreign key to the single EventSettings row."  (describes the blocker)
Good: "A booking can record which of several events it belongs to."

Include the hidden assumptions the idea depends on, not only what it says outright.
Mark a claim critical when the idea, as stated, cannot work if the claim fails.
Quote the source words exactly."""

# Added to SYSTEM only when doc sections are given (docs feature), so a run without docs
# sends exactly the prompt above.
DOCS_RULES = """

The project's docs are given below, each section headed by its path:line. Use them:
- A doc may suggest a claim the code must settle (a convention, where logic lives, what a
  model is for). Write it as an ordinary claim and set doc_ref to that section's path:line.
- When the idea goes against a decision the docs record ("no payment provider", "a single
  event"), add one claim "The idea is consistent with the documented decision that ...",
  with doc_decision true and doc_ref set. These are shown to the reader as flags and never
  decide the call, so do not mark them critical.
Docs may be out of date; never treat them as proof."""


class DocDraftClaim(DraftClaim):
    doc_ref: str = Field("", description="path:line of the doc section this claim comes from, exactly as given; empty if none")
    doc_decision: bool = Field(False, description="True only for a claim that the idea is consistent with a decision the docs record")


class DocDraftClaims(BaseModel):
    claims: list[DocDraftClaim] = Field(min_length=1, max_length=6)


def clean_doc_refs(claims: list[Claim], docs: list[dict]) -> list[Claim]:
    """Blank any doc_ref that is not one of the sections given, and drop the decision flag
    from a claim left without one: a flag must point at a real decision."""
    known = {ref(d) for d in docs}
    out = []
    for c in claims:
        doc_ref = c.doc_ref.strip().strip("[]")
        if doc_ref not in known:
            doc_ref = ""
        out.append(c.model_copy(update={"doc_ref": doc_ref,
                                        "doc_decision": c.doc_decision and bool(doc_ref)}))
    return out


def extract_claims(state: SpikeState) -> dict:
    docs = state.get("docs") or []
    schema = DocDraftClaims if docs else DraftClaims
    llm = model_for("extract_claims").with_structured_output(schema, method="json_schema")
    out = llm.invoke([
        ("system", SYSTEM + (DOCS_RULES if docs else "")),
        ("user", f"Idea:\n{state['hypothesis']}\n\n"
                 f"Repo map:\n{json.dumps(state['repo_map'], indent=1)}" + docs_block(docs)),
    ])
    claims = [
        Claim(id=f"c{i}", text=d.text, source=d.source, critical=d.critical,
              doc_ref=getattr(d, "doc_ref", ""), doc_decision=getattr(d, "doc_decision", False))
        for i, d in enumerate(out.claims, 1)
    ]
    return {"claims": clean_doc_refs(claims, docs) if docs else claims}
