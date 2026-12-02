import json
import subprocess
from pathlib import Path

import pytest

from spike_agent import recheck as RC
from spike_agent.state import Verdict


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    repo, ideas = tmp_path / "target", tmp_path / "ideas"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "models.py").write_text("class Guest: ...\n")
    (repo / "README.md").write_text("hi\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one")
    ideas.mkdir()
    (ideas / "guests.md").write_text("Add a seat field to Guest")
    monkeypatch.setattr(RC, "HISTORY", tmp_path / "history")
    return repo, ideas


def runner(*calls):
    """A stand-in for the graph: returns these calls in order; an exception is raised."""
    seen = []

    def run(text, tid):
        seen.append(tid)
        c = calls[len(seen) - 1]
        if isinstance(c, Exception):
            raise c
        return {"verdict": Verdict(call=c, reasons=[f"because {c}"], gaps=[], next_experiment=""),
                "repo_map": {"relevant_files": ["app/models.py:1"]}}
    run.seen = seen
    return run


def history(repo):
    return [json.loads(line) for line in (RC.HISTORY / f"{repo.name}.jsonl").read_text().splitlines()]


def test_first_run_then_skip_when_files_unchanged(setup, capsys):
    repo, ideas = setup
    run = runner("go")
    assert RC.recheck(repo, ideas, False, run) == 0
    assert "first run" in capsys.readouterr().out
    # an unrelated file changes: the idea's files did not, so it is skipped
    (repo / "README.md").write_text("changed\n")
    git(repo, "commit", "-qam", "two")
    assert RC.recheck(repo, ideas, False, run) == 0
    assert len(run.seen) == 1 and "skipped" in capsys.readouterr().out
    # --force runs it anyway
    run2 = runner("go")
    assert RC.recheck(repo, ideas, True, run2) == 0 and len(run2.seen) == 1


def test_changed_file_reruns_and_flip_exits_1(setup, capsys):
    repo, ideas = setup
    RC.recheck(repo, ideas, False, runner("go"))
    (repo / "app" / "models.py").write_text("class Guest:\n    seat = None\n")
    git(repo, "commit", "-qam", "two")
    assert RC.recheck(repo, ideas, False, runner("no-go")) == 1
    out = capsys.readouterr().out
    assert "CHANGED go -> no-go" in out and "because no-go" in out
    assert [r["call"] for r in history(repo)] == ["go", "no-go"]


def test_changed_idea_text_reruns(setup):
    repo, ideas = setup
    RC.recheck(repo, ideas, False, runner("go"))
    (ideas / "guests.md").write_text("Add a seat field and a row field to Guest")
    run = runner("go")
    assert RC.recheck(repo, ideas, False, run) == 0 and len(run.seen) == 1


def test_failed_idea_exits_1_and_is_not_the_baseline(setup, capsys):
    repo, ideas = setup
    RC.recheck(repo, ideas, False, runner("go"))
    (repo / "app" / "models.py").write_text("class Guest:\n    seat = None\n")
    git(repo, "commit", "-qam", "two")
    assert RC.recheck(repo, ideas, False, runner(RuntimeError("model down"))) == 1
    assert "no verdict (RuntimeError: model down)" in capsys.readouterr().out
    rows = history(repo)
    assert rows[-1]["call"] is None and rows[-1]["error"].startswith("RuntimeError")
    # the next run compares against the last run that reached a verdict, not the failure
    assert RC.recheck(repo, ideas, False, runner("no-go")) == 1
    assert "CHANGED go -> no-go" in capsys.readouterr().out


def test_skip_reason_runs_when_old_commit_is_gone_or_no_files(setup):
    repo, _ = setup
    prev = {"idea_hash": "h", "sha": "0" * 40, "relevant_files": ["app/models.py"]}
    assert RC.skip_reason(prev, "h", repo) is None  # unknown commit: git exits 128
    assert RC.skip_reason(prev | {"relevant_files": []}, "h", repo) is None
    assert RC.skip_reason(None, "h", repo) is None


def test_no_ideas_is_an_error(setup, tmp_path):
    repo, _ = setup
    (tmp_path / "empty").mkdir()
    with pytest.raises(SystemExit, match="no .md ideas"):
        RC.recheck(repo, tmp_path / "empty", False, runner())
