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


def test_protected_paths():
    patterns = ["evals/score.py", "evals/patches/", "factory/"]
    changed = ["src/spike_agent/agents.py", "evals/score.py", "evals/patches/a.diff",
               "factory/gate.py", "evals/score.pyc", "tests/test_core.py"]
    assert protected_hits(changed, patterns) == ["evals/score.py", "evals/patches/a.diff", "factory/gate.py"]


def test_protected_file_lists_the_targets_a_builder_could_move():
    patterns = protected_patterns()
    for path in ("src/spike_agent/nodes/verdict.py", "evals/cases.yaml", "evals/score.py",
                 "evals/run.py", "trial/bugloc/run.py", "factory/"):
        assert path in patterns
