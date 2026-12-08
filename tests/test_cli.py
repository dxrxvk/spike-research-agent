"""bugloc run refuses a bad --issue path with a one-line message. No model is called."""
import sys
from types import SimpleNamespace

import pytest

import bugloc.agent
from bugloc import cli


@pytest.fixture
def calls(monkeypatch):
    """Replace locate with a fake that records its arguments."""
    seen = []

    def fake_locate(repo_path, issue):
        seen.append((repo_path, issue))
        return SimpleNamespace(files=["src/a.py"], function="f", reasoning="because",
                               tokens=10, seconds=1.0)

    monkeypatch.setattr(bugloc.agent, "locate", fake_locate)
    return seen


def run(monkeypatch, repo, issue):
    monkeypatch.setattr(sys, "argv", ["bugloc", "run", "--repo", str(repo), "--issue", str(issue)])
    return cli.main()


def refused(monkeypatch, repo, issue):
    """Run and return the SystemExit message, checking it is one line naming the path."""
    with pytest.raises(SystemExit) as e:
        run(monkeypatch, repo, issue)
    message = e.value.code
    assert isinstance(message, str)
    assert "\n" not in message
    assert str(issue) in message
    return message


def test_missing_issue_file(monkeypatch, tmp_path, calls):
    issue = tmp_path / "nope.txt"
    assert refused(monkeypatch, tmp_path, issue) == f"{issue} does not exist"
    assert calls == []


def test_issue_path_is_a_directory(monkeypatch, tmp_path, calls):
    issue = tmp_path / "a_dir"
    issue.mkdir()
    assert refused(monkeypatch, tmp_path, issue) == f"{issue} is a directory, not a file"
    assert calls == []


def test_issue_file_is_not_utf8(monkeypatch, tmp_path, calls):
    issue = tmp_path / "issue.txt"
    issue.write_bytes(b"\xff\xfe\xff")
    assert refused(monkeypatch, tmp_path, issue).startswith(f"{issue} cannot be read: ")
    assert calls == []


@pytest.mark.parametrize("content", ["", " \n\t\n "])
def test_empty_or_whitespace_only_issue_file(monkeypatch, tmp_path, calls, content):
    issue = tmp_path / "issue.txt"
    issue.write_text(content)
    assert refused(monkeypatch, tmp_path, issue) == f"{issue} is empty"
    assert calls == []


def test_valid_issue_file(monkeypatch, tmp_path, calls, capsys):
    issue = tmp_path / "issue.txt"
    issue.write_text("The parser drops the last row.\n")
    assert run(monkeypatch, tmp_path, issue) == 0
    assert calls == [(str(tmp_path.resolve()), "The parser drops the last row.\n")]
    assert "1. src/a.py" in capsys.readouterr().out
