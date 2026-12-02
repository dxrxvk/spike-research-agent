import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..agents import run_read_agent, with_retry
from ..state import Evidence, WorkerInput
from ..tools import PathEscape, resolve


class Finding(BaseModel):
    # Field order matters: the model writes its evidence before it picks a label, so the
    # label follows from the proof instead of the proof being argued after the fact.
    proof: str = Field(description="path:line references with a short quote of each line, and why they settle the claim")
    conclusion: str = Field(description="One sentence: is the claim, exactly as worded, true, false, or not settled?")
    claim_is: Literal["true", "false", "not settled"] = Field(
        description="Must match the conclusion: true if the lines prove the claim as worded, false if they disprove it")


# Tool calls each check may make before it must answer. Each call resends the whole
# conversation, so this is the main lever on a check's tokens and time. Was 15.
MAX_TOOL_CALLS = 10

RESULT = {"true": "holds", "false": "fails", "not settled": "unclear"}

_SAYS_TRUE = re.compile(r"\bis true\b|\bclaim (holds|is confirmed|is correct)\b|\bconfirm(s|ed|ing)? the claim\b", re.I)
_SAYS_FALSE = re.compile(r"\bis false\b|\bis not (true|supported)\b|\bdoes not hold\b|\bdisprove", re.I)


def label(finding: Finding) -> tuple[str, str]:
    """Map the model's label to a result. When the label and the written conclusion disagree,
    the conclusion decides: it is written straight after the proof and, in every such case
    read from the eval runs, it matched the proof while the label did not. The disagreement
    is flagged in the evidence so it stays visible and countable."""
    result = RESULT[finding.claim_is]
    text = re.sub(r"[*_`]", "", finding.conclusion)  # models bold the key word: "is **true**"
    bare = re.sub(r"[^a-z ]", "", text.lower()).strip()  # local models often answer "false."
    says_true = bare == "true" or bool(_SAYS_TRUE.search(text))
    says_false = bare == "false" or bool(_SAYS_FALSE.search(text))
    if says_true == says_false:  # the conclusion says neither, or both: nothing to go on
        return result, ""
    said = "holds" if says_true else "fails"
    # A "not settled" label is only overruled by a one-word conclusion, which leaves no doubt.
    if result == said or (result == "unclear" and bare not in ("true", "false")):
        return result, ""
    return said, f"label contradicted the conclusion (said {finding.claim_is!r}); the conclusion decides"


_DASH = r"[-\u2010-\u2015]"
_CITE = re.compile(
    rf"([\w./-]+\.[A-Za-z]{{1,5}})"                         # a file path with an extension
    rf"(?::|[`*\s(,]{{1,6}}(?:lines?|L)\s*)"                  # ":" or " (lines "
    rf"(\d+)(?:\s*{_DASH}\s*(\d+))?")


def check_citations(proof: str, repo_path: str) -> tuple[list[tuple[str, int, int]], list[str]]:
    """Find path:line citations in a proof and check each against the repo.

    Returns (valid as (path, start, end), invalid as the cited text). A citation is valid
    when the file exists inside the repo and the first line is within it."""
    root = Path(repo_path).resolve()
    valid, invalid, seen = [], [], set()
    for m in _CITE.finditer(proof):
        path, start = m.group(1).lstrip("./"), int(m.group(2))
        end = int(m.group(3)) if m.group(3) else start
        if (path, start, end) in seen:
            continue
        seen.add((path, start, end))
        try:
            target = resolve(root, path)
            ok = target.is_file() and 1 <= start <= len(target.read_text(errors="replace").splitlines())
        except (PathEscape, OSError):
            ok = False
        if ok:
            valid.append((path, start, max(start, end)))
        else:
            invalid.append(m.group(0))
    return valid, invalid


SYSTEM = """You settle one claim about a codebase by reading code. You cannot run anything.
Judge the claim exactly as it is worded, not whether it is good news for anyone.
Write the proof first: cite every line as path:line exactly as read_file numbers it.
Then write a one-sentence conclusion, then the label that matches it:
"true" if the lines prove the claim, "false" if they disprove it, "not settled" when
reading can't decide it (say what would: a test run, a diff, a live service). Do not guess."""


def read_check(payload: WorkerInput) -> dict:
    claim = payload["claim"]
    from .ground_claims import notes_block  # local import: ground_claims imports this module
    task = (f"Claim {claim.id}: {claim.text}{notes_block(claim)}\n\nPlan: {claim.plan}\n\n"
            f"Repo map:\n{json.dumps(payload['repo_map'], indent=1)}")
    # A malformed reply from the model would otherwise turn this check into "unclear", and
    # one unclear check is enough to turn a go into needs-first.
    (finding, tokens, seconds), _ = with_retry(f"read_check {claim.id}", lambda: run_read_agent(
        "read_check", payload["repo_path"], SYSTEM, task, Finding, max_tool_calls=MAX_TOOL_CALLS
    ))
    result, flag = label(finding)
    proof = f"{finding.proof}\n\nConclusion: {finding.conclusion}" + (f" [{flag}]" if flag else "")
    return {"evidence": [Evidence(claim_id=claim.id, result=result,
                                  proof=proof, tokens=tokens, seconds=seconds)]}
