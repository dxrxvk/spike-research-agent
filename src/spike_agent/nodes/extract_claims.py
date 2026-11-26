import json

from pydantic import BaseModel, Field

from ..config import model_for
from ..state import Claim, SpikeState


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


def extract_claims(state: SpikeState) -> dict:
    llm = model_for("extract_claims").with_structured_output(DraftClaims, method="json_schema")
    out: DraftClaims = llm.invoke([
        ("system", SYSTEM),
        ("user", f"Idea:\n{state['hypothesis']}\n\n"
                 f"Repo map:\n{json.dumps(state['repo_map'], indent=1)}"),
    ])
    claims = [
        Claim(id=f"c{i}", text=d.text, source=d.source, critical=d.critical)
        for i, d in enumerate(out.claims, 1)
    ]
    return {"claims": claims}
