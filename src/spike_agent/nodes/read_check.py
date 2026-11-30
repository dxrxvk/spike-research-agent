import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..agents import run_read_agent
from ..state import Evidence, WorkerInput
from ..tools import PathEscape, resolve


class Finding(BaseModel):
    # Field order matters: the model writes its evidence before it picks a label, so the
    # label follows from the proof instead of the proof being argued after the fact.
    proof: str = Field(description="path:line references with a short quote of each line, and why they settle the claim")
    conclusion: str = Field(description="One sentence: is the claim, exactly as worded, true, false, or not settled?")
    claim_is: Literal["true", "false", "not settled"] = Field(
        description="Must match the conclusion: true if the lines prove the claim as worded, false if they disprove it")


class DocFinding(Finding):
    # Last, so the label is still chosen from the proof before the doc is compared.
    doc_mismatch: str = Field("", description="If the code contradicts the doc section the claim came from, say how in one sentence; else empty")


RESULT = {"true": "holds", "false": "fails", "not settled": "unclear"}

_SAYS_TRUE = re.compile(r"\bis true\b|\bclaim (holds|is confirmed|is correct)\b|\bconfirm(s|ed|ing)? the claim\b", re.I)
_SAYS_FALSE = re.compile(r"\bis false\b|\bis not (true|supported)\b|\bdoes not hold\b|\bdisprove", re.I)


def label(finding: Finding) -> tuple[str, str]:
    """Map the model's label to a result, downgrading to unclear when its own words disagree."""
    result = RESULT[finding.claim_is]
    text = re.sub(r"[*_`]", "", finding.conclusion)  # models bold the key word: "is **true**"
    bare = re.sub(r"[^a-z ]", "", text.lower()).strip()  # local models often answer "false."
    says_true = bare == "true" or bool(_SAYS_TRUE.search(text))
    says_false = bare == "false" or bool(_SAYS_FALSE.search(text))
    contradicts = (result == "fails" and says_true and not says_false) or (
        result == "holds" and says_false and not says_true)
    if contradicts:
        return "unclear", f"label contradicted the conclusion (said {finding.claim_is!r})"
    return result, ""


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
    from .collect_docs import ref  # local imports: ground_claims imports this module
    from .ground_claims import notes_block
    task = (f"Claim {claim.id}: {claim.text}{notes_block(claim)}\n\nPlan: {claim.plan}\n\n"
            f"Repo map:\n{json.dumps(payload['repo_map'], indent=1)}")
    section = next((d for d in payload.get("docs") or [] if ref(d) == claim.doc_ref), None)
    if section:
        task += (f"\n\nThis claim comes from the doc section {claim.doc_ref} ({section['heading']}):\n"
                 f"{section['text'].strip()}\n\nThe doc may be out of date. Settle the claim from "
                 "the code, and if the code contradicts the doc, say how in doc_mismatch.")
    finding, tokens, seconds = run_read_agent(
        "read_check", payload["repo_path"], SYSTEM, task, DocFinding if section else Finding,
        max_tool_calls=15,
    )
    result, flag = label(finding)
    proof = f"{finding.proof}\n\nConclusion: {finding.conclusion}" + (f" [{flag}]" if flag else "")
    return {"evidence": [Evidence(claim_id=claim.id, result=result,
                                  proof=proof, tokens=tokens, seconds=seconds,
                                  doc_mismatch=getattr(finding, "doc_mismatch", "").strip())]}
