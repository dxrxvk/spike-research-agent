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
    assert row["contradictions"] == 1 and row["worker_errors"] == 0
    crashed = score(case, repo, "needs-first", evidence + [
        Evidence(claim_id="c3", result="unclear", proof="worker error: ValueError: boom")])
    assert crashed["worker_errors"] == 1 and crashed["unclear_rate"] == 0.5  # not inflated
    miss = score(case, repo, "go", [])
    assert not miss["call_match"] and miss["anchor_recall"] == 0 and miss["citation_validity"] is None
    s = summarise([row | {"seconds": 1}, miss | {"seconds": 3}])
    assert s["call_match"] == 0.5 and s["stability"] == 0.5 and s["seconds"] == 2


def test_index_and_grounding(repo):
    from spike_agent.nodes.ground_claims import ground, notes_block
    from spike_agent.nodes.index_repo import build_index
    (repo / "app" / "views.py").write_text("def scan(request):\n    return None\n")
    (repo / "app" / "ui.js").write_text("const bookedTickets = 1\n")
    index = build_index(str(repo))
    syms = {(s["name"], s["kind"], s["path"], s["line"], s["parent"]) for s in index["symbols"]}
    assert ("Guest", "class", "app/models.py", 1, None) in syms
    assert ("arrived", "field", "app/models.py", 2, "Guest") in syms
    assert ("scan", "function", "app/views.py", 1, None) in syms
    assert index["python_files"] == 2 and index["other_source_files"] == 1

    text = ("The `Guest` model in app/models.py (lines 40-90) has `Guest.arrived` and "
            "`booked_tickets`; `bookedTickets` is set; see frontend/main.py and `SECRET_KEY`.")
    notes = ground(text, index, str(repo))
    joined = "\n".join(notes)
    assert "path `frontend/main.py` does not exist" in joined
    assert "`Guest` is defined at app/models.py:1" in joined
    assert "`arrived` is defined at app/models.py:2 (field of Guest)" in joined
    assert "`booked_tickets` is not defined" in joined and "appears nowhere" in joined
    assert "first appears at app/ui.js:1" in joined            # found by text search, not the index
    assert "does not exist" in joined and "lines 40-90" not in text.replace("(lines 40-90)", "")
    assert "hunter2" not in joined and "`SECRET_KEY` is not defined" in joined  # .env never read
    c = claim(1).model_copy(update={"grounding": notes})
    assert notes_block(c).count("\n- ") == len(notes) and notes_block(claim(2)) == ""


def test_grounding_flags_a_class_outside_the_cited_lines(repo):
    from spike_agent.nodes.ground_claims import ground
    from spike_agent.nodes.index_repo import build_index
    (repo / "app" / "big.py").write_text("x = 1\n" * 5 + "class Booking:\n    pass\n")
    notes = ground("`Booking` in app/big.py (lines 1-3) links to an event.",
                   build_index(str(repo)), str(repo))
    assert any("defined at app/big.py:6, outside the cited lines 1-3" in n for n in notes)
    # the range is checked against the name just before it, and a file name is not a symbol
    ok = ground("`Booking` in app/big.py (lines 5-7) uses `Guest`, per `README.md`.",
                build_index(str(repo)), str(repo))
    assert not any("outside the cited lines" in n for n in ok)
    (repo / "Makefile").write_text("test:\n")
    assert ground("Run via `Makefile`.", build_index(str(repo)), str(repo)) == []


def test_old_claims_load_without_grounding():
    assert Claim.model_validate({"id": "c1", "text": "t", "source": "s", "critical": True}).grounding == []


def test_eval_cases_load_and_pairs_expand():
    from evals.cases import load_cases
    cases = load_cases()
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert all(c["expected_call"] in ("go", "no-go", "needs-first") and c["source"] for c in cases)
    pairs = {}
    for c in cases:
        if c.get("pair"):
            pairs.setdefault(c["pair"], []).append(c)
    assert pairs
    for name, (a, b) in pairs.items():
        absent, present = sorted((a, b), key=lambda c: c["expected_call"] == "go")
        assert (absent["expected_call"], present["expected_call"]) == ("no-go", "go"), name
        assert present["anchors"] and absent["absent"] == present["anchors"] and not absent["anchors"]
        assert absent["hypothesis"] == present["hypothesis"]
        for c in (a, b):
            assert not c["patch"] or (Path("evals/patches") / c["patch"]).is_file(), c["id"]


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
    assert "repo_index" not in final and "docs" not in final   # features are off by default


def test_features_switch(monkeypatch):
    from spike_agent import config
    monkeypatch.delenv("SPIKE_FEATURES", raising=False)
    assert config.features() == {}                              # models.yaml ships both off
    monkeypatch.setenv("SPIKE_FEATURES", "grounding, docs")
    assert config.features() == {"grounding": True, "docs": True} and config.feature("docs")
    monkeypatch.setenv("SPIKE_FEATURES", "docs=off,grounding")
    assert config.features() == {"grounding": True} and not config.feature("docs")
    monkeypatch.setenv("SPIKE_FEATURES", "")
    assert config.features() == {}
    monkeypatch.setenv("SPIKE_FEATURES", "grounding,dcos")
    with pytest.raises(ValueError, match="dcos"):
        config.features()
    monkeypatch.setenv("SPIKE_FEATURES", "docs,alternative=check")   # the setting is part of the label
    assert config.feature_labels() == ["alternative=check", "docs"]


def test_run_config_labels_the_trace(monkeypatch):
    from spike_agent import config
    monkeypatch.setenv("SPIKE_PROFILE", "anthropic")
    monkeypatch.setenv("SPIKE_FEATURES", "docs")
    cfg = config.run_config("t1", name="eval:x", tags=("eval",), case="x", repeat=2)
    assert cfg["configurable"] == {"thread_id": "t1"} and cfg["run_name"] == "eval:x"
    assert cfg["tags"] == ["profile:anthropic", "feature:docs", "eval"]
    assert cfg["metadata"] == {"profile": "anthropic", "features": ["docs"], "case": "x", "repeat": 2}
    for var in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert config.tracing_on() is False and config.tracing_notice() is None   # no key, no upload


def test_doc_sections_and_selection(repo):
    from spike_agent.nodes.collect_docs import MAX_CHARS, all_sections, select
    (repo / "README.md").write_text(
        "Ticketing for one party.\n\n# Payments\n\nNo payment provider: guests pay by bank "
        "transfer.\n\n```\n# not a heading\n```\n\n## Design decisions\n\nA single event only.\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.rst").write_text(
        "Check-in\n========\n\nGuests are ticked off a printed list on arrival.\n\n"
        "Colours\n-------\n\nThe poster is orange.\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "notes.md").write_text("# Payments\n\npayment provider test notes\n")
    for folder in (".github", ".claude/notes", ".claude/skills/review"):
        (repo / folder).mkdir(parents=True)
    (repo / ".github" / "PULL_REQUEST_TEMPLATE.md").write_text("# Payments\n\nhidden\n")
    (repo / ".claude" / "notes" / "scratch.md").write_text("# Payments\n\nhidden\n")
    (repo / ".claude" / "skills" / "review" / "SKILL.md").write_text("# Money\n\nInteger cents.\n")
    found = all_sections(str(repo))
    assert {s["path"] for s in found if s["path"].startswith(".")} == {".claude/skills/review/SKILL.md"}
    found = [s for s in found if not s["path"].startswith(".")]
    labels = {(s["path"], s["line"], s["heading"]) for s in found}
    assert labels == {("README.md", 1, ""), ("README.md", 3, "Payments"),
                      ("README.md", 11, "Design decisions"),
                      ("docs/guide.rst", 1, "Check-in"), ("docs/guide.rst", 6, "Colours")}
    assert "# not a heading" in next(s for s in found if s["heading"] == "Payments")["text"]

    picked = select(found, "Add a card payment provider so guests can pay online")
    assert [s["heading"] for s in picked] == ["Payments", "Check-in"]   # strongest match first
    picked = select(found, "Sell tickets for a second event")
    assert picked[0]["heading"] == "Design decisions"           # rule-like heading ranks first
    assert select(found, "Rewrite everything in Rust") == []
    big = [{"path": "a.md", "line": i, "heading": "h", "text": "event " + "x" * 1400} for i in range(9)]
    assert sum(len(s["text"]) for s in select(big, "event")) <= MAX_CHARS


def test_doc_selection_uses_repo_map_names():
    from spike_agent.nodes.collect_docs import map_terms, select
    found = [
        {"path": "README.md", "line": 1, "heading": "Scope", "text": "One EventSettings row per deployment."},
        {"path": "README.md", "line": 5, "heading": "Tickets", "text": "Tickets sell out for the second night."},
        {"path": "README.md", "line": 9, "heading": "Layout", "text": "Models live in models.py, views in views.py."},
    ]
    repo_map = {"relevant_files": ["tickets/event_settings.py", "tickets/models.py", "tickets/views.py"],
                "data_models": ["tickets/models.py:12 EventSettings"], "routes": ["tickets/urls.py:4"]}
    assert map_terms(repo_map) == {"ticket", "event", "setting"}      # generic model/view/url dropped
    hyp = "Sell for a second night"
    assert [s["heading"] for s in select(found, hyp)] == ["Tickets"]
    picked = [s["heading"] for s in select(found, hyp, repo_map)]
    assert picked == ["Tickets", "Scope"]                  # the idea's own words still lead
    assert select(found, "Rewrite in Rust", {"relevant_files": [], "data_models": [], "routes": []}) == []


def test_graph_with_grounding_and_docs_on(monkeypatch, repo, tmp_path):
    import subprocess
    from spike_agent.nodes import index_repo as index_module
    (repo / "README.md").write_text("# Arrival\n\nGuests are marked as arrived at the door.\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    monkeypatch.setenv("SPIKE_FEATURES", "grounding,docs")
    monkeypatch.setattr(index_module, "CACHE", tmp_path / "maps")
    monkeypatch.setattr(G, "map_repo", lambda s: {"repo_map": {"stack": "test"}})
    monkeypatch.setattr(G, "extract_claims", lambda s: {"claims": [Claim(
        id="c1", text="`Guest` has `arrived` and `booked_tickets`", source="s", critical=True)]})
    monkeypatch.setattr(G, "plan_checks", lambda s: {})
    monkeypatch.setattr(G, "read_check", lambda p: {"evidence": [ev(1, "holds")]})
    monkeypatch.setattr(G, "verdict", lambda s: {"verdict": None})

    g = G.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}
    g.invoke({"hypothesis": "Record guest arrival at the door", "repo_path": str(repo)}, cfg)
    waiting = g.get_state(cfg)
    assert waiting.next == ("approve_plan",)
    shown = waiting.tasks[0].interrupts[0].value["claims"][0]["grounding"]
    assert any("`Guest` is defined at app/models.py:1" in n for n in shown)
    assert any("`booked_tickets` is not defined" in n for n in shown)

    g.invoke(Command(resume={"approve": "all"}), cfg)
    final = g.get_state(cfg).values
    assert [(d["path"], d["line"], d["heading"]) for d in final["docs"]] == [("README.md", 1, "Arrival")]
    assert final["repo_index"]["python_files"] == 1 and (tmp_path / "maps").is_dir()
    assert final["claims"][0].status == "done"


# map_repo retry, eval subsets, details and resume -----------------------------

def test_map_repo_retries_once_then_gives_up(monkeypatch, repo):
    from spike_agent.nodes import map_repo as M

    good = M.RepoMap(stack="py", relevant_files=[], data_models=[], routes=[], test_command="", notes="")
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("map_repo: model did not return a valid RepoMap")
        return good, 0, 0.0

    monkeypatch.setattr(M, "run_read_agent", flaky)
    out = M.map_repo({"hypothesis": "h", "repo_path": str(repo)})
    assert out["map_attempts"] == 2 and out["repo_map"]["stack"] == "py"

    def broken(*a, **k):
        calls.append(1)
        raise ValueError("still broken")

    calls.clear()
    monkeypatch.setattr(M, "run_read_agent", broken)
    with pytest.raises(ValueError, match="still broken"):
        M.map_repo({"hypothesis": "h", "repo_path": str(repo)})
    assert len(calls) == M.ATTEMPTS


def test_eval_subsets_name_real_cases():
    from evals.cases import SUBSETS, load_cases, select
    cases = load_cases()
    quick = select(cases, SUBSETS["quick"])
    assert len(quick) == 12
    assert {c["source"] for c in quick} == {"click", "httpx", "fea-bench", "nocode-bench", "ticketing"}
    assert {c["expected_call"] for c in quick} == {"go", "no-go", "needs-first"}
    with pytest.raises(ValueError, match="nope"):
        select(cases, ["nope"])


def test_eval_details_keep_claims_and_proof():
    from evals.run import details
    case = {"id": "x", "expected_call": "go", "hypothesis": "h"}
    values = {"repo_map": {"stack": "py"},
              "claims": [Claim(id="c1", text="t", source="s", critical=True, grounding=["note"])],
              "evidence": [Evidence(claim_id="c1", result="fails", proof="a.py:1 shows it")]}
    d = details(case, 2, values, None)
    assert d["claims"][0] == {"id": "c1", "text": "t", "critical": True, "approved": False,
                              "plan": "", "grounding": ["note"], "doc_ref": "", "doc_decision": False}
    assert d["evidence"] == [{"claim_id": "c1", "result": "fails", "proof": "a.py:1 shows it",
                              "doc_mismatch": ""}]
    assert d["verdict"] is None and d["repeat"] == 2
    assert details(case, 1, {}, "boom")["claims"] == []  # a run that crashed before any claims


def test_eval_resume_skips_finished_runs(monkeypatch, tmp_path, capsys):
    import json
    import sys

    from evals import run as R

    monkeypatch.setenv("SPIKE_FEATURES", "")
    monkeypatch.setenv("SPIKE_PROFILE", "ollama")  # main() sets this; let monkeypatch restore it
    cases = [{"id": "a", "source": "s", "expected_call": "go", "hypothesis": "h"},
             {"id": "b", "source": "s", "expected_call": "go", "hypothesis": "h"}]
    monkeypatch.setattr(R, "load_cases", lambda: cases)
    monkeypatch.setattr(R, "checkout", lambda case: tmp_path)
    ran = []

    def fake(case, repo, n):
        ran.append((case["id"], n))
        row = {"case": case["id"], "source": "s", "expected": "go", "call": "go", "call_match": True,
               "anchor_recall": None, "citation_validity": None, "unclear_rate": None,
               "contradictions": 0, "worker_errors": 0, "seconds": 1.0, "error": None}
        return row, {"case": case["id"], "repeat": n}

    monkeypatch.setattr(R, "run_case", fake)
    out = tmp_path / "r.jsonl"
    done = fake(cases[0], tmp_path, 1)[0] | {"profile": "ollama", "features": "none", "repeat": 1}
    out.write_text(json.dumps(done) + "\n")
    ran.clear()

    monkeypatch.setattr(sys, "argv", ["evals.run", "--profile", "ollama", "--repeat", "2", "--resume", str(out)])
    R.main()
    assert ran == [("a", 2), ("b", 1), ("b", 2)]
    assert len(out.read_text().splitlines()) == 4
    assert len((tmp_path / "r-details.jsonl").read_text().splitlines()) == 3

    monkeypatch.setattr(sys, "argv", ["evals.run", "--profile", "anthropic", "--resume", str(out)])
    with pytest.raises(SystemExit, match="not"):
        R.main()


# docs: doc claims, flags and mismatches -------------------------------------

class FakeLLM:
    """Stands in for model_for(node): records the schema and messages, returns `reply`."""

    def __init__(self, reply):
        self.reply, self.schema, self.messages = reply, None, None

    def with_structured_output(self, schema, **_):
        self.schema = schema
        return self

    def invoke(self, messages):
        self.messages = messages
        return self.reply(self.schema) if callable(self.reply) else self.reply


DOCS = [{"path": "README.md", "line": 3, "heading": "Design decisions", "text": "A single event only.\n"}]


def test_extract_claims_without_docs_sends_todays_prompt(monkeypatch):
    from spike_agent.nodes import extract_claims as E
    fake = FakeLLM(E.DraftClaims(claims=[E.DraftClaim(text="t", source="s", critical=True)]))
    monkeypatch.setattr(E, "model_for", lambda node: fake)
    out = E.extract_claims({"hypothesis": "h", "repo_map": {"stack": "py"}})
    assert fake.schema is E.DraftClaims and fake.messages[0] == ("system", E.SYSTEM)
    assert fake.messages[1][1] == 'Idea:\nh\n\nRepo map:\n{\n "stack": "py"\n}'
    assert out["claims"][0].doc_ref == "" and not out["claims"][0].doc_decision


def test_extract_claims_with_docs_keeps_only_real_refs(monkeypatch):
    from spike_agent.nodes import extract_claims as E
    reply = E.DocDraftClaims(claims=[
        E.DocDraftClaim(text="ok", source="s", critical=False, doc_ref="[README.md:3]", doc_decision=True),
        E.DocDraftClaim(text="made up", source="s", critical=False, doc_ref="NOTES.md:9", doc_decision=True),
        E.DocDraftClaim(text="plain", source="s", critical=True),
    ])
    fake = FakeLLM(reply)
    monkeypatch.setattr(E, "model_for", lambda node: fake)
    claims = E.extract_claims({"hypothesis": "h", "repo_map": {}, "docs": DOCS})["claims"]
    assert fake.schema is E.DocDraftClaims and fake.messages[0][1].endswith(E.DOCS_RULES)
    assert "[README.md:3] Design decisions\nA single event only." in fake.messages[1][1]
    assert [(c.doc_ref, c.doc_decision) for c in claims] == [("README.md:3", True), ("", False), ("", False)]


def test_plan_checks_adds_conventions_only_with_docs(monkeypatch):
    from spike_agent.nodes import plan_checks as P
    fake = FakeLLM(P.CheckPlans(plans=[]))
    monkeypatch.setattr(P, "model_for", lambda node: fake)
    state = {"claims": [claim(1, approved=False)], "repo_map": {}}
    P.plan_checks(state)
    assert "Project conventions" not in fake.messages[1][1]
    P.plan_checks(state | {"docs": DOCS})
    assert "Project conventions" in fake.messages[1][1] and "[README.md:3]" in fake.messages[1][1]


def test_read_check_compares_with_the_doc_only_for_doc_claims(monkeypatch):
    from spike_agent.nodes import read_check as RC
    seen = []

    def fake_agent(node, repo_path, system, task, schema, max_tool_calls):
        seen.append((schema, task))
        extra = {"doc_mismatch": " Booking has an event field "} if schema is RC.DocFinding else {}
        return schema(proof="a.py:1", conclusion="The claim is true.", claim_is="true", **extra), 5, 1.0

    monkeypatch.setattr(RC, "run_read_agent", fake_agent)
    plain = RC.read_check({"claim": claim(1), "repo_path": "/r", "repo_map": {}, "docs": DOCS})
    assert seen[-1][0] is RC.Finding and "doc section" not in seen[-1][1]
    assert plain["evidence"][0].doc_mismatch == ""
    doc = RC.read_check({"claim": claim(2, doc_ref="README.md:3"), "repo_path": "/r", "repo_map": {},
                         "docs": DOCS})
    assert seen[-1][0] is RC.DocFinding and "A single event only." in seen[-1][1]
    assert doc["evidence"][0].doc_mismatch == "Booking has an event field"


def test_doc_decisions_flag_but_never_change_the_call():
    from spike_agent.nodes.verdict import doc_flags
    claims = [claim(1, critical=True), claim(2, doc_decision=True, doc_ref="README.md:3")]
    evidence = [ev(1, "holds"), ev(2, "fails"),
                Evidence(claim_id="c1", result="holds", proof="x.py:1", doc_mismatch="docs say one event")]
    assert make_call(claims, evidence) == "go"
    conflicts, mismatches = doc_flags(claims, evidence)
    assert conflicts == ["reverses a documented decision: t (README.md:3)"]
    assert mismatches == ["docs and code disagree: docs say one event (c1)"]
    assert doc_flags([claim(2, doc_decision=True, doc_ref="README.md:3")], [ev(2, "holds")]) == ([], [])


def test_dispatch_passes_docs_only_when_collected():
    sends = G.dispatch({"claims": [claim(1)], "repo_path": "/r"})
    assert "docs" not in sends[0].arg
    sends = G.dispatch({"claims": [claim(1)], "repo_path": "/r", "docs": DOCS})
    assert sends[0].arg["docs"] == DOCS


# suggestion -----------------------------------------------------------------

def test_suggestion_keeps_only_cited_items(monkeypatch, repo):
    from spike_agent.nodes import suggest as S
    from spike_agent.state import Verdict
    (repo / "README.md").write_text("Intro\n\n# Design decisions\n\nA single event only.\n")
    fake = FakeLLM(S.Advice(
        blockers=["Guest has no event link (app/models.py:1)", "it is hard", "see app/models.py:99"],
        approach=["Keep one event per deployment, as README.md:3 records", "add a service layer"],
        next_step="Add an event field"))
    monkeypatch.setattr(S, "model_for", lambda node: fake)
    v = Verdict(call="no-go", reasons=[], gaps=[], next_experiment="",
                doc_conflicts=["reverses a documented decision: x (README.md:3)"])
    out = S.suggest({"hypothesis": "h", "repo_path": str(repo), "claims": [claim(1, critical=True)],
                     "evidence": [ev(1, "fails")], "verdict": v, "docs": DOCS})["suggestion"]
    assert out.blockers == ["Guest has no event link (app/models.py:1)"]
    assert out.approach == ["Keep one event per deployment, as README.md:3 records"]
    assert out.dropped == 3 and out.next_step == "Add an event field"
    prompt = fake.messages[1][1]
    assert "Call: no-go" in prompt and "reverses a documented decision" in prompt and "[README.md:3]" in prompt
    assert S.suggest({"verdict": None}) == {}


def test_graph_tail_follows_the_switches(monkeypatch):
    monkeypatch.setenv("SPIKE_FEATURES", "")
    assert "suggest" not in G.build().get_graph().nodes
    monkeypatch.setenv("SPIKE_FEATURES", "suggestion")
    edges = {(e.source, e.target) for e in G.build().get_graph().edges}
    assert ("verdict", "suggest") in edges and ("suggest", "__end__") in edges
    assert ("verdict", "__end__") not in edges
    monkeypatch.setenv("SPIKE_FEATURES", "suggestion,alternative=check")
    edges = {(e.source, e.target) for e in G.build().get_graph().edges}
    assert {("verdict", "suggest"), ("suggest", "alternative"), ("alternative", "__end__")} <= edges


# alternative ----------------------------------------------------------------

def _alt_state(repo, call):
    from spike_agent.state import Verdict
    return {"hypothesis": "Sell tickets for a second event", "repo_path": str(repo),
            "repo_map": {"stack": "py"}, "claims": [claim(1, critical=True)],
            "evidence": [ev(1, "fails")],
            "verdict": Verdict(call=call, reasons=[], gaps=[], next_experiment="")}


def test_alternative_is_skipped_on_go_or_when_off(monkeypatch, repo):
    from spike_agent.nodes import alternative as A
    monkeypatch.setattr(A, "model_for", lambda node: pytest.fail("no model call expected"))
    monkeypatch.setenv("SPIKE_FEATURES", "alternative=propose")
    assert A.alternative(_alt_state(repo, "go")) == {}
    monkeypatch.setenv("SPIKE_FEATURES", "")
    assert A.alternative(_alt_state(repo, "no-go")) == {}


def test_alternative_propose_is_untested_and_cited(monkeypatch, repo):
    from spike_agent.nodes import alternative as A
    fake = FakeLLM(A.Proposal(goal="inferred goal", idea="Run a second copy for the other event",
                              why=["Guest is per deployment (app/models.py:1)", "simpler"]))
    monkeypatch.setattr(A, "model_for", lambda node: fake)
    monkeypatch.setattr(A, "check_idea", lambda *a: pytest.fail("propose must not check"))
    monkeypatch.setenv("SPIKE_FEATURES", "alternative=propose")
    alt = A.alternative(_alt_state(repo, "no-go"))["alternative"]
    assert (alt.goal, alt.goal_inferred, alt.call) == ("inferred goal", True, None)
    assert alt.why == ["Guest is per deployment (app/models.py:1)"] and alt.dropped == 1
    assert not fake.messages[1][1].startswith("Goal:")

    alt = A.alternative(_alt_state(repo, "no-go") | {"goal": "two events in one year"})["alternative"]
    assert (alt.goal, alt.goal_inferred) == ("two events in one year", False)
    assert fake.messages[1][1].startswith("Goal: two events in one year")


def test_alternative_check_runs_the_steps_once_without_touching_the_run(monkeypatch, repo):
    from spike_agent.nodes import alternative as A
    fake = FakeLLM(A.Proposal(goal="g", idea="Second deployment", why=[]))
    monkeypatch.setattr(A, "model_for", lambda node: fake)
    seen = {}

    def fake_extract(s):
        seen["hypothesis"], seen["map"], seen["docs"] = s["hypothesis"], s["repo_map"], s.get("docs")
        return {"claims": [claim(1, critical=True, approved=False), claim(2, approved=False)]}

    checked = []
    monkeypatch.setattr(A, "extract_claims", fake_extract)
    monkeypatch.setattr(A, "ground_claims", lambda s: pytest.fail("no index, so no grounding"))
    monkeypatch.setattr(A, "plan_checks", lambda s: {})
    monkeypatch.setattr(A, "read_check", lambda p: checked.append(p) or {"evidence": [
        Evidence(claim_id=p["claim"].id, result="holds", proof="app/models.py:1")]})
    monkeypatch.setenv("SPIKE_FEATURES", "alternative=check")
    state = _alt_state(repo, "no-go") | {"docs": DOCS}
    out = A.alternative(state)
    alt = out["alternative"]
    assert seen == {"hypothesis": "Second deployment", "map": {"stack": "py"}, "docs": DOCS}
    assert [p["claim"].id for p in checked] == ["c1", "c2"] and all(p["claim"].approved for p in checked)
    assert checked[0]["docs"] == DOCS
    assert alt.call == "go" and [e.claim_id for e in alt.evidence] == ["c1", "c2"]
    assert set(out) == {"alternative"}               # the run's own evidence and claims are untouched
    assert state["evidence"] == [ev(1, "fails")]


def test_graph_with_every_switch_on_checkpoints_and_prints(monkeypatch, repo, tmp_path, capsys):
    import subprocess

    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from spike_agent import cli
    from spike_agent.nodes import alternative as A
    from spike_agent.nodes import index_repo as index_module
    from spike_agent.state import Alternative, Suggestion, Verdict
    (repo / "README.md").write_text("# Design decisions\n\nA single event only.\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    monkeypatch.setenv("SPIKE_FEATURES", "grounding,docs,suggestion,alternative=propose")
    monkeypatch.setattr(index_module, "CACHE", tmp_path / "maps")
    monkeypatch.setattr(G, "map_repo", lambda s: {"repo_map": {"stack": "test"}})
    monkeypatch.setattr(G, "extract_claims", lambda s: {"claims": [
        claim(1, critical=True, approved=False),
        claim(2, approved=False, doc_decision=True, doc_ref="README.md:1")]})
    monkeypatch.setattr(G, "plan_checks", lambda s: {})
    monkeypatch.setattr(G, "read_check", lambda p: {"evidence": [ev(int(p["claim"].id[1:]), "fails")]})
    monkeypatch.setattr(G, "verdict", lambda s: {"verdict": Verdict(
        call=make_call(s["claims"], s["evidence"]), reasons=["r"], gaps=[], next_experiment="n",
        doc_conflicts=["reverses a documented decision: t (README.md:1)"])})
    monkeypatch.setattr(G, "suggest", lambda s: {"suggestion": Suggestion(
        blockers=["b (app/models.py:1)"], next_step="s", dropped=1)})
    monkeypatch.setattr(A, "model_for", lambda node: FakeLLM(A.Proposal(goal="g", idea="i", why=[])))

    serde = JsonPlusSerializer(allowed_msgpack_modules=cli.CHECKPOINT_TYPES)
    g = G.build(checkpointer=InMemorySaver(serde=serde))
    cfg = {"configurable": {"thread_id": "t"}}
    g.invoke({"hypothesis": "Sell tickets for a second event", "repo_path": str(repo)}, cfg)
    g.invoke(Command(resume={"approve": "all"}), cfg)
    values = g.get_state(cfg).values
    assert values["verdict"].call == "no-go"         # c1 decides it; the failed doc decision only flags
    assert isinstance(values["suggestion"], Suggestion) and isinstance(values["alternative"], Alternative)
    assert values["alternative"].call is None

    cli._print(values)
    out = capsys.readouterr().out
    assert "reverses a documented decision" in out and "blocker: b (app/models.py:1)" in out
    assert "Alternative (untested)" in out and "goal (inferred): g" in out


def test_old_verdicts_and_claims_load_with_doc_defaults():
    from spike_agent.state import Verdict
    v = Verdict.model_validate({"call": "go", "reasons": [], "gaps": [], "next_experiment": ""})
    assert v.doc_conflicts == [] and v.doc_mismatches == []
    c = Claim.model_validate({"id": "c1", "text": "t", "source": "s", "critical": False})
    assert c.doc_ref == "" and c.doc_decision is False
