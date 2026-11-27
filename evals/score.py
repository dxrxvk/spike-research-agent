"""Scores for one run. Plain code only: no model judges anything here."""

from collections import Counter
from pathlib import Path

from spike_agent.nodes.read_check import check_citations
from spike_agent.state import Evidence

NEAR = 5  # a citation this many lines from an anchor match still counts


def anchor_lines(repo: Path, anchor: dict) -> list[int]:
    text = (repo / anchor["path"]).read_text(errors="replace")
    return [i for i, line in enumerate(text.splitlines(), 1) if anchor["pattern"] in line]


def anchor_found(repo: Path, anchor: dict, evidence: list[Evidence]) -> bool:
    lines = anchor_lines(repo, anchor)
    for e in evidence:
        valid, _ = check_citations(e.proof, str(repo))
        for path, start, end in valid:
            if path == anchor["path"] and any(start - NEAR <= n <= end + NEAR for n in lines):
                return True
        if anchor["path"] in e.proof and anchor["pattern"] in e.proof:
            return True
    return False


def score(case: dict, repo: Path, call: str | None, evidence: list[Evidence]) -> dict:
    valid = invalid = 0
    for e in evidence:
        v, i = check_citations(e.proof, str(repo))
        valid, invalid = valid + len(v), invalid + len(i)
    # A crashed check is stored as "unclear" by graph.safe(); count it as an error instead.
    errors = [e for e in evidence if e.proof.startswith("worker error:")]
    judged = [e for e in evidence if e not in errors]
    anchors = case.get("anchors", [])
    found = sum(anchor_found(repo, a, evidence) for a in anchors)
    return {
        "call": call,
        "call_match": call == case["expected_call"],
        "anchor_recall": found / len(anchors) if anchors else None,
        "citations": valid + invalid,
        "citation_validity": valid / (valid + invalid) if valid + invalid else None,
        "unclear_rate": (sum(e.result == "unclear" for e in judged) / len(judged)
                         if judged else None),
        "worker_errors": len(errors),
        "contradictions": sum("[label contradicted" in e.proof for e in evidence),
        "checks": len(evidence),
        "tokens": sum(e.tokens for e in evidence),
    }


def mean(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def summarise(rows: list[dict]) -> dict:
    calls = Counter(r["call"] for r in rows)
    return {
        "runs": len(rows),
        "call_match": mean([r["call_match"] for r in rows]),
        "calls": dict(calls),
        "stability": calls.most_common(1)[0][1] / len(rows),
        "anchor_recall": mean([r["anchor_recall"] for r in rows]),
        "citation_validity": mean([r["citation_validity"] for r in rows]),
        "unclear_rate": mean([r["unclear_rate"] for r in rows]),
        "contradictions": sum(r["contradictions"] for r in rows),
        "worker_errors": sum(r.get("worker_errors", 0) for r in rows),
        "seconds": mean([r["seconds"] for r in rows]),
    }
