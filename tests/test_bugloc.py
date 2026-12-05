"""The localiser's check of the model's answer against the repo. No model is called."""
from pathlib import Path

import pytest

import bugloc.agent as agent
from bugloc.agent import Localisation, locate, norm, split_valid

NOTE = "not files in this repo"


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg" / "sub").mkdir(parents=True)
    for name in ("a.py", "b.py", "c.py", "d.py"):
        (root / "pkg" / name).write_text("x = 1\n")
    (tmp_path / "outside.py").write_text("x = 1\n")
    return str(root)


def answer(files, function="f1", tokens=100, seconds=1.0):
    return Localisation(reasoning=f"why {function}", files=files, function=function), tokens, seconds


@pytest.fixture
def fake(monkeypatch):
    """Replace the model call. Returns (queue of answers or exceptions, tasks it was given)."""
    queue, tasks = [], []

    def run_read_agent(node, repo_path, system, task, schema, max_tool_calls):
        tasks.append(task)
        out = queue.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(agent, "run_read_agent", run_read_agent)
    return queue, tasks


def test_junk_then_valid_uses_the_second_answer(repo, fake):
    queue, tasks = fake
    queue += [answer(["$key"]), answer(["pkg/a.py"], "f2", 200, 2.0)]
    out = locate(repo, "it crashes on $key")
    assert out.files == ["pkg/a.py"]
    assert out.function == "f2"
    assert out.reasoning == "why f2"
    assert len(tasks) == 2
    assert (out.tokens, out.seconds, out.attempts) == (300, 3.0, 2)
    assert NOTE not in tasks[0]
    assert "it crashes on $key" in tasks[1] and NOTE in tasks[1] and "'$key'" in tasks[1]


def test_junk_then_junk_returns_no_files_and_does_not_raise(repo, fake):
    queue, tasks = fake
    queue += [answer(["True", "False"]), answer(["'"], "f2")]
    out = locate(repo, "bug")
    assert out.files == []
    assert out.function == "f1"
    assert len(tasks) == 2
    assert out.attempts == 2


def test_valid_first_time_is_one_call_and_unchanged(repo, fake):
    queue, tasks = fake
    queue += [answer(["pkg/a.py", "pkg/b.py"], tokens=123, seconds=4.5)]
    out = locate(repo, "bug")
    assert out.files == ["pkg/a.py", "pkg/b.py"]
    assert (out.function, out.tokens, out.seconds, out.attempts) == ("f1", 123, 4.5, 1)
    assert len(tasks) == 1

    queue += [answer(["`./pkg/a.py:10`"])]
    assert locate(repo, "bug").files == ["pkg/a.py"]
    assert len(tasks) == 2  # one call each


def test_first_valid_drops_later_junk_without_asking_again(repo, fake):
    queue, tasks = fake
    queue += [answer(["pkg/a.py", "$key", "pkg/sub"])]
    out = locate(repo, "bug")
    assert out.files == ["pkg/a.py"]
    assert len(tasks) == 1 and out.attempts == 1


def test_first_invalid_keeps_later_valid_when_second_answer_is_junk(repo, fake):
    queue, tasks = fake
    queue += [answer(["$key", "pkg/b.py"]), answer(["nope"], "f2")]
    out = locate(repo, "bug")
    assert out.files == ["pkg/b.py"]
    assert out.function == "f1"
    assert len(tasks) == 2
    assert "'$key'" in tasks[1] and "pkg/b.py" not in tasks[1]


def test_path_outside_the_repo_is_rejected(repo, fake):
    queue, tasks = fake
    escape = "pkg/../../outside.py"
    queue += [answer([escape]), answer(["pkg/a.py"], "f2")]
    out = locate(repo, "bug")
    assert out.files == ["pkg/a.py"]
    assert len(tasks) == 2

    names = [escape, "", "pkg", "the bug is in the parser " * 200]
    assert len(names[-1]) == 5000
    assert split_valid(repo, names) == ([], names)


def test_second_ask_failing_keeps_the_first_answer(repo, fake, capsys):
    queue, tasks = fake
    queue += [answer(["$key", "pkg/b.py"]), ValueError("bad json")]
    out = locate(repo, "bug")
    assert out.files == ["pkg/b.py"]
    assert (out.function, out.tokens, out.seconds, out.attempts) == ("f1", 100, 1.0, 2)
    assert len(tasks) == 2
    assert "second ask failed" in capsys.readouterr().err


def test_at_most_three_files(repo, fake):
    queue, tasks = fake
    queue += [answer(["pkg/a.py", "pkg/b.py", "pkg/c.py", "pkg/d.py"])]
    assert locate(repo, "bug").files == ["pkg/a.py", "pkg/b.py", "pkg/c.py"]
    assert len(tasks) == 1


@pytest.fixture
def dot_repo(repo):
    """The repo with a source file in a dot-leading folder and a secrets file."""
    root = Path(repo)
    (root / ".github" / "scripts").mkdir(parents=True)
    (root / ".github" / "scripts" / "release.py").write_text("x = 1\n")
    (root / ".env").write_text("KEY=1\n")
    return repo


@pytest.mark.parametrize("written, cleaned", [
    ("./src/x.py", "src/x.py"),
    ("src/x.py", "src/x.py"),
    (".github/scripts/release.py", ".github/scripts/release.py"),
    ("./.github/a.py", ".github/a.py"),
    ("../x.py", "../x.py"),
    ("/abs/path.py", "abs/path.py"),
    (".//src/x.py", "src/x.py"),
    ("././src/x.py", "src/x.py"),
    ("`src/x.py`", "src/x.py"),
    ("src/x.py:12", "src/x.py"),
    ("src/x.py:12-20", "src/x.py"),
    (".env", ".env"),
    ("", ""),
    (".\\src\\x.py", ".\\src\\x.py"),
])
def test_norm_table(written, cleaned):
    assert norm(written) == cleaned


def test_dot_leading_folder_file_is_returned_in_one_run(dot_repo, fake):
    queue, tasks = fake
    queue += [answer([".github/scripts/release.py", "pkg/a.py"])]
    out = locate(dot_repo, "bug")
    assert out.files == [".github/scripts/release.py", "pkg/a.py"]
    assert out.attempts == 1 and len(tasks) == 1

    queue += [answer(["./.github/scripts/release.py", "./pkg/a.py"])]
    out = locate(dot_repo, "bug")
    assert out.files == [".github/scripts/release.py", "pkg/a.py"]
    assert out.attempts == 1 and len(tasks) == 2  # one run each


def test_split_valid_dot_names(dot_repo):
    names = [".github/scripts/release.py", ".env", "../outside.py", "/pkg/a.py"]
    assert split_valid(dot_repo, names) == (
        [".github/scripts/release.py", "pkg/a.py"], [".env", "../outside.py"])
