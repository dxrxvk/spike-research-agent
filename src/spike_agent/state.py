"""Run state. Claims, evidence and challenges are Pydantic models so merge, verdict and
evals work on structured data, not free text."""

import operator
from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field


class Claim(BaseModel):
    id: str
    text: str = Field(description="A statement a file, diff or test result can settle")
    source: str = Field(description="The hypothesis or RFC line it came from, quoted")
    check: Literal["read", "spike"] = "read"
    plan: str = Field("", description="What the worker will do to settle it")
    critical: bool = Field(description="If this fails, the idea fails as stated")
    approved: bool = False
    status: Literal["pending", "done"] = "pending"
    grounding: list[str] = Field(default_factory=list, description="What code search found about names in the claim")
    doc_ref: str = ""             # path:line of the doc section that raised it (docs feature)
    doc_decision: bool = False    # "the idea is consistent with documented decision X": flagged, never decides the call


class Evidence(BaseModel):
    claim_id: str
    result: Literal["holds", "fails", "unclear"]
    proof: str = Field(description="file:line references, a diff, or test output")
    tokens: int = 0
    seconds: float = 0.0
    doc_mismatch: str = ""  # where the cited doc and the code disagree (docs feature)


class Challenge(BaseModel):
    claim_id: str
    text: str
    settleable: bool
    proposed_check: str | None = None


class Verdict(BaseModel):
    call: Literal["go", "no-go", "needs-first"]
    reasons: list[str]
    gaps: list[str]
    next_experiment: str
    doc_conflicts: list[str] = []   # documented decisions the idea reverses; never change the call
    doc_mismatches: list[str] = []  # docs and code disagree


class Suggestion(BaseModel):
    """Advice after the verdict (suggestion feature). Every item cites code or a doc
    section; uncited items are dropped by code. The call never reads this."""
    blockers: list[str] = []
    approach: list[str] = []
    next_step: str = ""
    dropped: int = 0  # items removed for lacking a valid citation


class Alternative(BaseModel):
    """One other idea toward the same goal, offered when the call isn't go (alternative
    feature). `call` is None when it was only proposed; with alternative=check it is the
    call from checking it the same way as the original idea."""
    goal: str
    goal_inferred: bool  # True when no --goal was given and the model stated it
    idea: str
    why: list[str] = []
    dropped: int = 0     # uncited reasons removed
    call: Literal["go", "no-go", "needs-first"] | None = None
    claims: list[Claim] = []
    evidence: list[Evidence] = []


class SpikeState(TypedDict, total=False):
    hypothesis: str
    repo_path: str
    git_sha: str
    repo_map: dict
    map_attempts: int  # 2 means map_repo failed once and was retried
    repo_index: dict
    docs: list[dict]  # doc sections that bear on the idea: {path, line, heading, text}
    claims: list[Claim]
    evidence: Annotated[list[Evidence], operator.add]
    challenges: list[Challenge]
    round: int
    verdict: Verdict | None
    suggestion: Suggestion
    goal: str  # what the idea is for, if the user said (spike run --goal)
    alternative: Alternative


class WorkerInput(TypedDict):
    """Payload a Send carries to one read_check or spike worker."""

    claim: Claim
    repo_path: str
    repo_map: dict
    docs: NotRequired[list[dict]]
