"""The factory's pass rule and protected-paths check. No model calls."""
import json

from factory import compare
from factory.gate import protected_hits, protected_patterns


def rows(hits: list[bool], errors: int = 0) -> list[dict]:
    out = [{"case": f"c{i // 3}", "hit1": h, "seconds": 60} for i, h in enumerate(hits)]
    for r in out[:errors]:
        r["error"] = "GraphRecursionError"
    return out


def summary(hits, errors=0):
    return compare.summarise(rows(hits, errors), "hit1")


def test_summary_counts_score_errors_and_steady_cases():
    s = summary([True, True, True, True, False, True], errors=1)
    assert (s["runs"], s["errors"], s["cases"], s["steady_cases"]) == (6, 1, 2, 0)
    assert summary([True, True, True, False, False, False])["steady_cases"] == 2
    assert round(s["score"], 2) == 0.83


def test_same_results_pass():
    assert compare.verdict(summary([True, False, True]), summary([True, False, True])) == []


def test_more_errors_fail():
    assert compare.verdict(summary([True] * 6, errors=1), summary([True] * 6, errors=2))


def test_required_error_drop():
    base, new = summary([True] * 12, errors=6), summary([True] * 12, errors=3)
    assert compare.verdict(base, new, min_error_drop=3) == []
    assert compare.verdict(base, new, min_error_drop=5)


def test_score_drop_fails_unless_inside_band():
    base, new = summary([True] * 6), summary([True] * 5 + [False])
    assert compare.verdict(base, new)
    assert compare.verdict(base, new, band=0.2) == []


def test_short_or_different_run_fails():
    base = summary([True] * 6)
    assert compare.verdict(base, summary([True] * 3))            # a whole case missing
    assert compare.verdict(base, summary([True] * 5))            # one repeat missing
    extra = compare.summarise(rows([True] * 6) + [{"case": "new", "hit1": True}], "hit1")
    assert compare.verdict(base, extra)                          # a case the baseline never had
    assert compare.verdict(base, summary([True] * 6)) == []


def test_empty_results_fail():
    assert compare.verdict(summary([True]), compare.summarise([], "hit1"))


def test_cli_exit_code(tmp_path, capsys):
    base, new = tmp_path / "base.jsonl", tmp_path / "new.jsonl"
    base.write_text("\n".join(json.dumps(r) for r in rows([True] * 3, errors=2)))
    new.write_text("\n".join(json.dumps(r) for r in rows([True] * 3)))
    assert compare.main([str(base), str(new), "--metric", "hit1"]) == 0
    assert compare.main([str(new), str(base), "--metric", "hit1"]) == 1
    assert "FAIL" in capsys.readouterr().out


def case_rows(hits_by_case: dict[str, list[bool]]) -> list[dict]:
    return [{"case": c, "hit1": h, "seconds": 10, "tokens": 1000} for c, hits in hits_by_case.items() for h in hits]


def test_case_is_right_on_a_majority_of_repeats():
    s = compare.summarise(case_rows({"a": [True, True, False], "b": [True, False, False]}), "hit1")
    assert compare.right(s, "a") and not compare.right(s, "b")
    assert s["tokens"] == 6000


def test_regression_outside_targets_fails_and_names_the_case():
    base = compare.summarise(case_rows({"a": [True] * 3, "b": [False] * 3, "c": [False] * 3}), "hit1")
    new = compare.summarise(case_rows({"a": [False] * 3, "b": [True] * 3, "c": [True] * 3}), "hit1")
    reasons = compare.verdict(base, new, targets=["b"])
    assert len(reasons) == 1 and "regression: a" in reasons[0]
    assert compare.flips(base, new) == ["a: right -> wrong (3 of 3 to 0 of 3)", "b: wrong -> right (0 of 3 to 3 of 3)",
                                        "c: wrong -> right (0 of 3 to 3 of 3)"]


def test_shaky_case_flipping_is_not_a_regression_on_its_own():
    base = compare.summarise(case_rows({"solid": [True] * 3, "shaky": [True, True, False]}), "hit1")
    new = compare.summarise(case_rows({"solid": [True] * 3, "shaky": [True, False, False]}), "hit1")
    assert compare.solid(base, "solid") and not compare.solid(base, "shaky")
    reasons = compare.verdict(base, new)
    assert len(reasons) == 1 and "score fell" in reasons[0]          # caught by the score, not as a regression
    assert compare.verdict(base, new, band=0.2) == []
    broken = compare.summarise(case_rows({"solid": [True, False, False], "shaky": [True, True, False]}), "hit1")
    assert any("regression: solid" in r for r in compare.verdict(base, broken, band=0.5))


def test_target_must_end_up_right():
    base = compare.summarise(case_rows({"a": [True] * 3, "b": [False] * 3}), "hit1")
    still_wrong = compare.summarise(case_rows({"a": [True] * 3, "b": [True, False, False]}), "hit1")
    fixed = compare.summarise(case_rows({"a": [True] * 3, "b": [True, True, False]}), "hit1")
    assert any("target b is still wrong" in r for r in compare.verdict(base, still_wrong, targets=["b"]))
    assert compare.verdict(base, fixed, targets=["b"]) == []
    assert any("not a case" in r for r in compare.verdict(base, fixed, targets=["zzz"]))


def test_one_lost_repeat_on_a_right_case_is_not_a_regression_but_lowers_the_score():
    base = compare.summarise(case_rows({"a": [True] * 3}), "hit1")
    new = compare.summarise(case_rows({"a": [True, True, False]}), "hit1")
    reasons = compare.verdict(base, new)
    assert len(reasons) == 1 and "score fell" in reasons[0]
    assert compare.verdict(base, new, band=0.34) == []


def test_bug_case_scoring():
    from bugloc_evals.run import score
    assert score(["a.py", "b.py"], ["a.py"]) == {"hit1": True, "hit3": True}
    assert score(["b.py", "a.py"], ["a.py"]) == {"hit1": False, "hit3": True}
    assert score([], ["a.py"]) == {"hit1": False, "hit3": False}


def test_model_paths_are_normalised():
    from bugloc.agent import norm
    assert norm("./src/x.py") == "src/x.py" and norm("`src/x.py:12`") == "src/x.py"


def test_protected_paths():
    patterns = ["evals/score.py", "evals/patches/", "factory/"]
    changed = ["src/spike_agent/agents.py", "evals/score.py", "evals/patches/a.diff",
               "factory/gate.py", "evals/score.pyc", "tests/test_core.py"]
    assert protected_hits(changed, patterns) == ["evals/score.py", "evals/patches/a.diff", "factory/gate.py"]


def test_protected_file_lists_the_targets_a_builder_could_move():
    patterns = protected_patterns()
    for path in ("bugloc_evals/", "factory/", "models.yaml", "src/spike_agent/nodes/verdict.py", "evals/score.py"):
        assert path in patterns


def _sample_run(passed: bool = True) -> tuple[dict, dict, str, str, dict]:
    summary = compare.summarise(case_rows({"a": [True] * 3, "b": [False] * 3}), "hit1")
    slim = {k: v for k, v in summary.items() if k not in ("case_runs", "case_hits")}
    status = {"stages": [{"stage": "review", "passed": True}, {"stage": "gate", "passed": False},
                         {"stage": "gate", "passed": passed, "baseline": slim, "new": slim,
                          "targets": ["b"], "changed": ["b: wrong -> right (0 of 3 to 3 of 3)"]}]}
    ticket = {"id": "X1", "title": "Do the thing", "change": "Change\n  one thing.", "evidence": "It fails."}
    plan = "# X1\n\n## Cause\nBecause.\n\n## Change\nEdit `a.py`.\n\n## Risks\nNone.\n"
    review = "## Verdict\nAPPROVE: fine.\n\n## Findings\n1. A nit.\n\n## Outside the ticket\nNone.\n"
    gate_cfg = {"run": "uv run python -m bugloc_evals.run --profile anthropic --repeat 3", "metric": "hit1",
                "price_per_mtok": 0.10}
    return ticket, status, plan, review, gate_cfg


def test_pr_description_is_built_from_the_run_record():
    from factory import pr
    title, body = pr.render(*_sample_run())
    assert title == "X1: Do the thing"
    for expected in ("## Ticket X1: Do the thing", "Change one thing.", "**Targets:** `b`", "## Gate: PASS",
                     "| Runs | 6 | 6 |", "- b: wrong -> right (0 of 3 to 3 of 3)", "Edit `a.py`.",
                     "APPROVE: fine.", "1. A nit.", "`anthropic` profile", "factory/runs/X1/"):
        assert expected in body, expected
    assert "Because." not in body and "Outside the ticket" not in body   # only the Change and review sections
    assert body.rstrip().endswith(pr.FOOTER)
    assert "Held-back" not in body
    ticket, status, plan, review, cfg = _sample_run()
    assert "## Held-back cases (report only)" in pr.render(ticket, status, plan, review, cfg,
                                                           (status["stages"][2]["baseline"],) * 2)[1]


def test_no_pr_for_a_ticket_that_failed_the_gate():
    import pytest

    from factory import pr
    with pytest.raises(SystemExit):
        pr.render(*_sample_run(passed=False))
    ticket, _, plan, review, cfg = _sample_run()
    with pytest.raises(SystemExit):
        pr.render(ticket, {"stages": []}, plan, review, cfg)


def test_no_pr_without_an_approved_review_or_with_missing_sections():
    import pytest

    from factory import pr
    ticket, status, plan, review, cfg = _sample_run()
    unreviewed = {"stages": [s for s in status["stages"] if s["stage"] != "review"]}
    rejected = {"stages": [{"stage": "review", "passed": False}, *unreviewed["stages"]]}
    for bad in (unreviewed, rejected):
        with pytest.raises(SystemExit):
            pr.render(ticket, bad, plan, review, cfg)
    with pytest.raises(SystemExit):
        pr.render(ticket, status, plan, "no verdict here", cfg)
    with pytest.raises(SystemExit):
        pr.render(ticket, status, "no change section", review, cfg)
    assert "profile" not in pr.render(ticket, status, plan, review, {**cfg, "run": "run-evals"})[1].split("## Plan")[0]


def test_markdown_section_extraction():
    from factory import pr
    md = "intro\n## One\nfirst\nmore\n## Two\nsecond\n"
    assert pr.section(md, "One") == "first\nmore" and pr.section(md, "Two") == "second" and pr.section(md, "Three") == ""


def test_baseline_only_moves_up():
    from factory import pr
    ticket, status, plan, review, cfg = _sample_run()
    gate = status["stages"][2]
    assert pr.baseline_moves(gate)                                   # equal score: the run becomes the baseline
    assert "new baseline" in pr.render(ticket, status, plan, review, cfg)[1]
    lower = {**gate, "new": {**gate["new"], "score": gate["baseline"]["score"] - 0.02}}
    assert not pr.baseline_moves(lower)
    body = pr.render(ticket, {"stages": [status["stages"][0], lower]}, plan, review, cfg)[1]
    assert "Leaves the baseline as it is" in body and "new baseline" not in body
    higher = {**gate, "new": {**gate["new"], "score": gate["baseline"]["score"] + 0.02}}
    assert pr.baseline_moves(higher)
