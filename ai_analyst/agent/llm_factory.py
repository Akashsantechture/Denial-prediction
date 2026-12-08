"""
ai_analyst/agent/llm_factory.py
-------------------------------
Builds the LangChain chat model used by the SME agents.

Switching provider is configuration only. Settings (read from ai_analyst/.env):

    AGENT_LLM_PROVIDER   provider key, default "gemini"
    AGENT_LLM_MODEL      model name, default GEMINI_MODEL or "gemini-2.5-flash"
    AGENT_LLM_TEMPERATURE  optional; unset uses the model's default (some
                         Gemini models ignore temperature and warn if it is sent)
    GEMINI_API           API key for the "gemini" provider (same key the
                         analyst service already uses)

To add another provider:
    1. install its LangChain package (e.g. `uv add langchain-openai`)
    2. add a builder function below and register it in _PROVIDERS
The agents themselves do not change.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel

_BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=_BASE_DIR / ".env", override=False)


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not set in ai_analyst/.env.")
    return value


def _build_gemini(model: str | None, temperature: float | None) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs = {}
    if temperature is not None:
        kwargs["temperature"] = temperature
    return ChatGoogleGenerativeAI(
        model=model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        google_api_key=_require_env("GEMINI_API"),
        max_retries=2,
        **kwargs,
    )


_PROVIDERS: dict[str, Callable[[str | None, float | None], BaseChatModel]] = {
    "gemini": _build_gemini,
}


def get_chat_model(
    provider: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> BaseChatModel:
    """Return a LangChain chat model for the configured provider."""
    provider = (provider or os.getenv("AGENT_LLM_PROVIDER", "gemini")).lower()
    model = model or os.getenv("AGENT_LLM_MODEL") or None
    if temperature is None and os.getenv("AGENT_LLM_TEMPERATURE"):
        temperature = float(os.environ["AGENT_LLM_TEMPERATURE"])

    try:
        builder = _PROVIDERS[provider]
    except KeyError:
        raise ValueError(
            f"Unknown AGENT_LLM_PROVIDER '{provider}'. "
            f"Available: {sorted(_PROVIDERS)}"
        ) from None

    return builder(model, temperature)
