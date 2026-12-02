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
    # label and conclusion disagree: the conclusion decides, and the result is flagged
    ("Therefore the claim is true.", "false", "holds"),
    ("Thus, confirming the claim.", "false", "holds"),
    ("The claim is false.", "true", "fails"),
    ("Therefore the claim is **true**.", "false", "holds"),
    ("false", "true", "fails"),
    ("False.", "true", "fails"),
    ("true", "false", "holds"),
    ("False", "false", "fails"),
    # "not settled" is only overruled by a one-word conclusion
    ("true", "not settled", "holds"),
    ("The claim is true if the tests pass, which reading cannot show.", "not settled", "unclear"),
    # a conclusion that says both, or neither, leaves the label alone
    ("It is true the field exists, but the claim is false.", "true", "holds"),
    ("The lines are shown above.", "false", "fails"),
])
def test_label_follows_conclusion_and_catches_contradictions(conclusion, claim_is, expected):
    f = Finding(proof="x.py:1 ...", conclusion=conclusion, claim_is=claim_is)
    result, flag = label(f)
    assert result == expected
    agree = {"true": "holds", "false": "fails", "not settled": "unclear"}[claim_is] == expected
    assert bool(flag) != agree and (agree or flag.startswith("label contradicted"))


def test_read_check_retries_a_malformed_reply(monkeypatch, repo):
    from spike_agent.nodes import read_check as RC
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("read_check: model did not return a valid Finding")
        return Finding(proof="a.py:1 x", conclusion="true", claim_is="true"), 10, 1.0

    monkeypatch.setattr(RC, "run_read_agent", flaky)
    claim = Claim(id="c1", text="t", source="s", critical=True)
    out = RC.read_check({"claim": claim, "repo_path": str(repo), "repo_map": {}})
    assert len(calls) == 2 and out["evidence"][0].result == "holds"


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
    assert len(calls) == 2


def test_eval_subsets_name_real_cases():
    from evals.cases import SUBSETS, load_cases, select
    cases = load_cases()
    quick = select(cases, SUBSETS["quick"])
    assert len(quick) == 12
    assert {c["source"] for c in quick} == {"click", "httpx", "fea-bench", "nocode-bench", "ticketing"}
    assert {c["expected_call"] for c in quick} == {"go", "no-go", "needs-first"}
    mini = select(cases, SUBSETS["mini"])
    assert sorted(c["expected_call"] for c in mini) == ["go"] * 3 + ["no-go"] * 3
    assert all(c in quick for c in mini)  # mini results can be read against quick ones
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
                              "plan": "", "grounding": ["note"]}
    assert d["evidence"] == [{"claim_id": "c1", "result": "fails", "proof": "a.py:1 shows it",
                              "tokens": 0, "seconds": 0.0}]
    assert d["verdict"] is None and d["repeat"] == 2 and d["dropped_claims"] == []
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


def test_claims_drop_test_runs_and_keep_one_critical():
    from spike_agent.nodes.extract_claims import DraftClaim, tidy

    def d(text, critical=False):
        return DraftClaim(text=text, source="idea", critical=critical)

    runs = ["Running `uv run python manage.py test tickets` passes, and a test checks the export.",
            "Running the repository’s test suite (`pytest`) after installing the extra passes all tests.",
            "Running the test command `detox` executes tests for invalid JSON.",
            "The test suite passes after installing the zstd extra.",
            "`manage.py test tickets` passes all seat‑counting tests."]
    reads = ["A booking records whether it has been confirmed.",
             "A test verifies that the option value is passed to the callback.",
             "CliRunner can run a command and capture stderr separately.",
             "A program can run a command group with environment variables as defaults.",
             "tests/test_termui.py covers passing hidden=True to progressbar()."]
    kept, dropped = tidy([d(t) for t in [reads[0], *runs, *reads[1:]]])
    assert [c.text for c in kept] == reads and dropped == runs
    assert kept[0].critical and "marked critical in code" in kept[0].source and not kept[1].critical

    kept, dropped = tidy([d("A booking can record its event.", critical=True), d("Bookings list an event.")])
    assert [c.critical for c in kept] == [True, False] and kept[0].source == "idea" and not dropped
    kept, dropped = tidy([d("Running pytest passes.")])  # never leave a run with no claims
    assert len(kept) == 1 and not dropped


def test_with_retry_reports_attempts(capsys):
    from spike_agent.agents import with_retry
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("bad json")
        return "ok"

    assert with_retry("extract_claims", flaky) == ("ok", 2)
    assert "extract_claims attempt 1 failed" in capsys.readouterr().err
    assert with_retry("x", lambda: 5) == (5, 1)


def test_with_retry_gives_up_at_once_when_a_retry_cannot_help():
    from spike_agent.agents import with_retry
    calls = []

    def down():
        calls.append(1)
        raise ConnectionError("Failed to connect to Ollama")

    with pytest.raises(ConnectionError):
        with_retry("map_repo", down)
    assert len(calls) == 1
