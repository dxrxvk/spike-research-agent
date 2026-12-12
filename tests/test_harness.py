"""The read-only tools, the retry and the model profiles. No model is called."""
import os
from pathlib import Path

import pytest

from bugloc.tools import PathEscape, make_tools, resolve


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


needs_symlink = pytest.mark.skipif(not hasattr(os, "symlink"), reason="os.symlink is unavailable")


@pytest.fixture
def linked_repo(tmp_path: Path):
    """A repo in its own directory, with a sibling directory that is outside it."""
    root = tmp_path / "repo"
    (root / "app").mkdir(parents=True)
    (root / "app" / "models.py").write_text("class Guest:\n    arrived = None\n")
    (root / ".env").write_text("SECRET_KEY=hunter2\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOKEN=outside-leak\n")
    return root


def _link(link: Path, target: Path):
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"cannot create a symlink here: {e}")


@needs_symlink
def test_grep_skips_symlink_to_file_outside_repo(linked_repo):
    _link(linked_repo / "link.txt", linked_repo.parent / "outside" / "secret.txt")
    grep = make_tools(str(linked_repo))[2]
    assert "outside-leak" not in grep.invoke({"pattern": "TOKEN"})


@needs_symlink
def test_grep_skips_symlink_to_secrets_file(linked_repo):
    _link(linked_repo / "notes.txt", linked_repo / ".env")
    grep = make_tools(str(linked_repo))[2]
    out = grep.invoke({"pattern": "SECRET"})
    assert "hunter2" not in out
    assert out == "no matches"


@needs_symlink
def test_grep_still_searches_ordinary_files_and_in_repo_links(linked_repo):
    _link(linked_repo / "link.txt", linked_repo.parent / "outside" / "secret.txt")
    _link(linked_repo / "notes.txt", linked_repo / ".env")
    _link(linked_repo / "alias.py", linked_repo / "app" / "models.py")
    grep = make_tools(str(linked_repo))[2]
    assert grep.invoke({"pattern": "arrived"}) == (
        "alias.py:2: arrived = None\napp/models.py:2: arrived = None"
    )


def test_read_past_end_says_how_many_lines(repo):
    (repo / "app" / "three.py").write_text("a\nb\nc\n")
    read_file = make_tools(str(repo))[1]
    assert read_file.invoke({"path": "app/three.py", "start": 10}) == (
        "error: app/three.py has 3 lines, so there is no line 10"
    )


def test_read_one_past_end_and_singular_line_count(repo):
    (repo / "app" / "three.py").write_text("a\nb\nc\n")
    (repo / "app" / "one.py").write_text("a\n")
    (repo / "app" / "empty.py").write_text("")
    read_file = make_tools(str(repo))[1]
    assert read_file.invoke({"path": "app/three.py", "start": 4}) == (
        "error: app/three.py has 3 lines, so there is no line 4"
    )
    assert read_file.invoke({"path": "app/one.py", "start": 2}) == (
        "error: app/one.py has 1 line, so there is no line 2"
    )
    assert read_file.invoke({"path": "app/empty.py", "start": 10}) == (
        "error: app/empty.py has 0 lines, so there is no line 10"
    )


def test_reads_inside_the_file_are_unchanged(repo):
    (repo / "app" / "three.py").write_text("a\nb\nc\n")
    (repo / "app" / "empty.py").write_text("")
    read_file = make_tools(str(repo))[1]
    whole = "1: a\n2: b\n3: c"
    assert read_file.invoke({"path": "app/three.py"}) == whole
    assert read_file.invoke({"path": "app/three.py", "start": 3}) == "3: c"
    assert read_file.invoke({"path": "app/three.py", "start": 2, "end": 2}) == (
        "2: b\n... 1 more lines"
    )
    assert read_file.invoke({"path": "app/three.py", "start": 0}) == whole
    assert read_file.invoke({"path": "app/three.py", "start": -5}) == whole
    assert read_file.invoke({"path": "app/empty.py"}) == ""


def test_warns_when_ollama_prompt_nears_context(capsys):
    from langchain_core.messages import AIMessage

    from bugloc.config import OLLAMA_CONTEXT
    from bugloc.harness import _warn_near_context
    usage = lambda n: {"input_tokens": n, "output_tokens": 1, "total_tokens": n + 1}  # noqa: E731
    _warn_near_context("locate", [AIMessage("a", usage_metadata=usage(100))])
    assert capsys.readouterr().err == ""
    _warn_near_context("locate", [AIMessage("a", usage_metadata=usage(OLLAMA_CONTEXT))])
    assert "locate prompt reached" in capsys.readouterr().err


def test_with_retry_reports_attempts(capsys):
    from bugloc.harness import with_retry
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("bad json")
        return "ok"

    assert with_retry("locate", flaky) == ("ok", 2)
    assert "locate attempt 1 failed" in capsys.readouterr().err
    assert with_retry("x", lambda: 5) == (5, 1)


def test_with_retry_gives_up_at_once_when_a_retry_cannot_help():
    from bugloc.harness import with_retry
    calls = []

    def down():
        calls.append(1)
        raise ConnectionError("Failed to connect to Ollama")

    with pytest.raises(ConnectionError):
        with_retry("locate", down)
    assert len(calls) == 1


def test_profile_comes_from_the_environment_then_models_yaml(monkeypatch):
    from bugloc import config
    monkeypatch.delenv("BUGLOC_PROFILE", raising=False)
    assert config.active_profile() == config._config()["profile"]
    monkeypatch.setenv("BUGLOC_PROFILE", "anthropic")
    assert config.active_profile() == "anthropic"


def test_every_profile_sets_the_locate_model():
    from bugloc import config
    from bugloc.agent import NODE
    for name, nodes in config._config()["profiles"].items():
        assert set(nodes) == {NODE}, name
        assert {"provider", "model", "effort"} <= set(nodes[NODE]), name
