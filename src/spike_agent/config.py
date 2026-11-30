import os
from functools import cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

MAX_TOKENS = 16000
# Ollama's default window is too small to read a repo. Past this, Ollama silently drops the
# oldest part of the prompt (system prompt first), so agents.py warns when a call gets close.
OLLAMA_CONTEXT = 65536


FEATURES = {"grounding", "docs", "suggestion", "alternative"}  # optional graph steps; see models.yaml `features:`


@cache
def _config() -> dict:
    return yaml.safe_load((ROOT / "models.yaml").read_text())


def features() -> dict[str, str | bool]:
    """Which optional steps are on. models.yaml `features:` sets the defaults;
    SPIKE_FEATURES="grounding,docs" replaces them for one run ("" switches all off)."""
    env = os.environ.get("SPIKE_FEATURES")
    if env is None:
        chosen = dict(_config().get("features") or {})
    else:
        chosen = {}
        for item in filter(None, (s.strip() for s in env.split(","))):
            name, _, value = item.partition("=")
            chosen[name] = value or True
    unknown = set(chosen) - FEATURES
    if unknown:
        raise ValueError(f"Unknown feature(s) {sorted(unknown)}; known: {sorted(FEATURES)}")
    return {k: v for k, v in chosen.items() if v not in (False, None, "off", "false")}


def feature(name: str) -> str | bool:
    return features().get(name, False)


def feature_labels() -> list[str]:
    """Sorted labels for the features that are on, with any setting: ["alternative=check",
    "docs"]. Runs that differ only in a setting must not share a label."""
    return [k if v is True else f"{k}={v}" for k, v in sorted(features().items())]


def active_profile() -> str:
    return os.environ.get("SPIKE_PROFILE") or _config()["profile"]


def _langsmith_env(name: str) -> str | None:
    """A LangSmith setting under either prefix it accepts (LANGSMITH_ or the older LANGCHAIN_)."""
    return os.environ.get(f"LANGSMITH_{name}") or os.environ.get(f"LANGCHAIN_{name}")


def tracing_on() -> bool:
    """True when runs are being sent to LangSmith: tracing switched on, and an API key set."""
    from langsmith import utils

    return bool(utils.tracing_is_enabled()) and bool(_langsmith_env("API_KEY"))


def tracing_notice() -> str | None:
    """One line to print before any traced run, since a trace uploads prompts and code."""
    if not tracing_on():
        return None
    return (f"tracing to LangSmith project {_langsmith_env('PROJECT') or 'default'!r} "
            "(prompts and code excerpts are uploaded; set LANGSMITH_TRACING=false to stop)")


def run_config(thread_id: str, name: str = "spike", tags: tuple[str, ...] = (), **metadata) -> dict:
    """Config for one graph run: its thread id, plus the name, tags and metadata shown on
    the LangSmith trace so runs can be filtered by profile, feature or eval case.
    The extra keys do nothing when tracing is off."""
    profile, on = active_profile(), feature_labels()
    return {
        "configurable": {"thread_id": thread_id},
        "run_name": name,
        "tags": [f"profile:{profile}", *(f"feature:{f}" for f in on), *tags],
        "metadata": {"profile": profile, "features": on, **metadata},
    }


@cache
def _models() -> dict:
    cfg = _config()
    profile = active_profile()
    try:
        return cfg["profiles"][profile]
    except KeyError:
        raise ValueError(f"Unknown profile {profile!r} in models.yaml") from None


def _provider_kwargs(provider: str, model: str, effort: str | None) -> dict:
    """Translate the shared `effort` setting into each provider's own parameter."""
    if provider == "anthropic":
        return {"max_tokens": MAX_TOKENS, "effort": effort}
    if provider == "ollama":
        # gpt-oss takes a thinking level; other thinking models (qwen3, gemma) only on/off.
        if model.startswith("gpt-oss"):
            reasoning = effort or "medium"
        else:
            reasoning = effort in ("medium", "high")
        return {"num_predict": MAX_TOKENS, "num_ctx": OLLAMA_CONTEXT, "reasoning": reasoning}
    raise ValueError(f"Unsupported provider {provider!r} in models.yaml")


def provider_for(node: str) -> str:
    return _models()[node]["provider"]


def model_for(node: str) -> BaseChatModel:
    cfg = _models()[node]
    provider, model = cfg["provider"], cfg["model"]
    return init_chat_model(
        model,
        model_provider=provider,
        **_provider_kwargs(provider, model, cfg.get("effort")),
    )
