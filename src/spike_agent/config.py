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


@cache
def _models() -> dict:
    cfg = yaml.safe_load((ROOT / "models.yaml").read_text())
    profile = os.environ.get("SPIKE_PROFILE") or cfg["profile"]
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
