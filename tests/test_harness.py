"""The read-only tools, the retry and the model profiles. No model is called."""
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
