from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from spike_agent import graph as G
from spike_agent.nodes.approve import apply_decision
from spike_agent.nodes.map_repo import drop_missing
from spike_agent.nodes.merge import consolidate
from spike_agent.nodes.read_check import Finding, check_citations, label
from spike_agent.nodes.verdict import make_call
from spike_agent.state import Claim, Evidence
from spike_agent.tools import PathEscape, make_tools, resolve


def claim(i, critical=False, approved=True, **kw):
    return Claim(id=f"c{i}", text="t", source="s", critical=critical, approved=approved, **kw)


def ev(i, result):
    return Evidence(claim_id=f"c{i}", result=result, proof="x.py:1")


# make_call ---------------------------------------------------------------

def test_all_hold_is_go():
    assert make_call([claim(1), claim(2)], [ev(1, "holds"), ev(2, "holds")]) == "go"


def test_critical_fail_is_no_go():
    assert make_call([claim(1, critical=True), claim(2)], [ev(1, "fails"), ev(2, "holds")]) == "no-go"


def test_noncritical_fail_is_needs_first():
    assert make_call([claim(1), claim(2)], [ev(1, "fails"), ev(2, "holds")]) == "needs-first"


def test_missing_evidence_counts_as_unclear():
    assert make_call([claim(1), claim(2)], [ev(1, "holds")]) == "needs-first"


def test_unapproved_claims_are_ignored():
    assert make_call([claim(1), claim(2, critical=True, approved=False)], [ev(1, "holds")]) == "go"


def test_conflicting_evidence_is_unclear():
    assert consolidate([ev(1, "holds"), ev(1, "fails")]) == {"c1": "unclear"}
    assert make_call([claim(1, critical=True)], [ev(1, "holds"), ev(1, "fails")]) == "needs-first"


# approval ----------------------------------------------------------------

def test_apply_decision():
    cs = [claim(i, approved=False) for i in (1, 2, 3)]
    out = apply_decision(cs, {"approve": ["c1"], "drop": ["c2"], "edit": {"c3": {"plan": "p"}}})
    assert [(c.id, c.approved, c.plan) for c in out] == [("c1", True, ""), ("c3", False, "p")]


def test_apply_decision_all():
    assert all(c.approved for c in apply_decision([claim(1, approved=False)], {"approve": "all"}))


# dispatch ----------------------------------------------------------------

def test_dispatch_nothing_pending_goes_to_verdict():
    assert G.dispatch({"claims": [claim(1, status="done")], "repo_path": "/r"}) == "verdict"
    assert G.dispatch({"claims": [claim(1, approved=False)], "repo_path": "/r"}) == "verdict"


def test_dispatch_sends_one_per_pending_claim():
    sends = G.dispatch({"claims": [claim(1), claim(2), claim(3, status="done")], "repo_path": "/r"})
    assert [(s.node, s.arg["claim"].id) for s in sends] == [("read_check", "c1"), ("read_check", "c2")]


def test_safe_turns_errors_into_unclear_evidence():
    def boom(payload):
        raise RuntimeError("nope")
    out = G.safe(boom)({"claim": claim(1)})
    assert out["evidence"][0].result == "unclear" and "nope" in out["evidence"][0].proof


# tools -------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path: Path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "models.py").write_text("class Guest:\n    arrived = None\n")
    (tmp_path / ".env").write_text("SECRET_KEY=hunter2\n")
    return tmp_path


def test_resolve_rejects_escape_and_secrets(repo):
    for bad in ["../etc/passwd", "/etc/passwd", "app/../../x", ".env"]:
        with pytest.raises(PathEscape):
            resolve(repo.resolve(), bad)


def test_tools_read_and_grep(repo):
    list_dir, read_file, grep = make_tools(str(repo))
    assert "app/" in list_dir.invoke({"path": "."})
    assert "2:     arrived = None" in read_file.invoke({"path": "app/models.py"})
    assert grep.invoke({"pattern": "arrived"}) == "app/models.py:2: arrived = None"
    assert "hunter2" not in grep.invoke({"pattern": "SECRET"})
    assert read_file.invoke({"path": "../x"}).startswith("error")


def test_map_drops_paths_that_do_not_exist(repo):
    m = drop_missing({"relevant_files": ["app/models.py", "app/models.py:2", "app/", "frontend/main.py",
                                         "../x", ".env"], "notes": "n"}, str(repo))
    assert m["relevant_files"] == ["app/models.py", "app/models.py:2", "app/"]
    assert "frontend/main.py" in m["notes"] and "../x" in m["notes"]


def test_warns_when_ollama_prompt_nears_context(capsys):
    from langchain_core.messages import AIMessage
    from spike_agent.agents import _warn_near_context
    from spike_agent.config import OLLAMA_CONTEXT
    usage = lambda n: {"input_tokens": n, "output_tokens": 1, "total_tokens": n + 1}
    _warn_near_context("read_check", [AIMessage("a", usage_metadata=usage(100))])
    assert capsys.readouterr().err == ""
    _warn_near_context("read_check", [AIMessage("a", usage_metadata=usage(OLLAMA_CONTEXT))])
    assert "read_check prompt reached" in capsys.readouterr().err


@pytest.mark.parametrize("conclusion,claim_is,expected", [
    ("The claim is true: load() takes no arguments.", "true", "holds"),
    ("The claim is false: no such field exists.", "false", "fails"),
    ("Reading cannot settle this without a test run.", "not settled", "unclear"),
    # the Event_ticketing failure: proof says true, label says false
    ("Therefore the claim is true.", "false", "unclear"),
    ("Thus, confirming the claim.", "false", "unclear"),
    ("The claim is false.", "true", "unclear"),
    ("Therefore the claim is **true**.", "false", "unclear"),
    # second Event_ticketing run: one-word conclusions that disagree with the label
    ("false", "true", "unclear"),
    ("False.", "true", "unclear"),
    ("true", "false", "unclear"),
    ("False", "false", "fails"),
])
def test_label_follows_conclusion_and_catches_contradictions(conclusion, claim_is, expected):
    f = Finding(proof="x.py:1 ...", conclusion=conclusion, claim_is=claim_is)
    assert label(f)[0] == expected


def test_check_citations(repo):
    proof = ("app/models.py:2 shows the field; `app/models.py` (lines 1\u20112) defines Guest. "
             "app/models.py:99 and app/missing.py:1 and ../x.py:1 are wrong.")
    valid, invalid = check_citations(proof, str(repo))
    assert valid == [("app/models.py", 2, 2), ("app/models.py", 1, 2)]
    assert len(invalid) == 3


def test_eval_scores(repo):
    from evals.score import score, summarise
    case = {"expected_call": "no-go", "anchors": [{"path": "app/models.py", "pattern": "arrived"},
                                                    {"path": "app/models.py", "pattern": "class Guest"}]}
    evidence = [Evidence(claim_id="c1", result="fails", proof="app/models.py:2 has arrived = None"),
                Evidence(claim_id="c2", result="unclear", proof="see app/nope.py:3 [label contradicted the conclusion]")]
    row = score(case, repo, "no-go", evidence)
    assert row["call_match"] and row["anchor_recall"] == 1.0   # line 1 is within NEAR of the cite
    assert row["citation_validity"] == 0.5 and row["unclear_rate"] == 0.5
    assert row["contradictions"] == 1
    miss = score(case, repo, "go", [])
    assert not miss["call_match"] and miss["anchor_recall"] == 0 and miss["citation_validity"] is None
    s = summarise([row | {"seconds": 1}, miss | {"seconds": 3}])
    assert s["call_match"] == 0.5 and s["stability"] == 0.5 and s["seconds"] == 2


# graph wiring, no model calls ---------------------------------------------

def test_graph_interrupts_fans_out_and_resumes(monkeypatch, repo):
    import subprocess
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)

    monkeypatch.setattr(G, "map_repo", lambda s: {"repo_map": {"stack": "test"}})
    monkeypatch.setattr(G, "extract_claims", lambda s: {"claims": [
        claim(1, critical=True, approved=False), claim(2, approved=False), claim(3, approved=False)]})
    monkeypatch.setattr(G, "plan_checks", lambda s: {})
    seen = []
    def fake_read(p):
        seen.append(p["claim"].id)
        return {"evidence": [ev(int(p["claim"].id[1]), "holds")]}
    monkeypatch.setattr(G, "read_check", fake_read)
    monkeypatch.setattr(G, "verdict", lambda s: {"verdict": None, "repo_map": {"call": make_call(s["claims"], s["evidence"])}})

    g = G.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}
    g.invoke({"hypothesis": "h", "repo_path": str(repo)}, cfg)
    snap = g.get_state(cfg)
    assert snap.next == ("approve_plan",) and not seen

    g.invoke(Command(resume={"approve": ["c1", "c2"], "drop": ["c3"]}), cfg)
    final = g.get_state(cfg).values
    assert sorted(seen) == ["c1", "c2"]
    assert [c.status for c in final["claims"]] == ["done", "done"]
    assert final["repo_map"]["call"] == "go"
