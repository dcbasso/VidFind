# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""AI provider layer (chat LLM) on top of LiteLLM.

Today only *local* providers (Ollama and OpenAI-compatible endpoints: LM Studio,
vLLM, llama.cpp). The `kind` field (local/remote) already exists in the database; remote
providers (Claude/OpenAI/Gemini) come later, together with secure key
storage. LiteLLM is imported on demand so it does not weigh on the `web` boot.
"""

from __future__ import annotations

import os

import requests

DISCOVER_TIMEOUT = 8
DEFAULT_CHAT_TIMEOUT = 600


# Parameters adjustable by the admin (`settings` table); without a saved value these defaults apply.
PARAM_SPECS = {   # key: (default, minimum, maximum, type)
    "ai_num_ctx": (8192, 2048, 131072, int),
    "ai_temperature_ask": (0.2, 0.0, 1.0, float),
    "ai_temperature_skill": (0.3, 0.0, 1.0, float),
    "ai_agent_max_steps": (5, 1, 8, int),
}


def ai_params() -> dict:
    """Effective parameters: admin setting > environment variable (num_ctx) > default."""
    out = {k: v[0] for k, v in PARAM_SPECS.items()}
    try:
        out["ai_num_ctx"] = int(os.environ.get("OLLAMA_NUM_CTX", out["ai_num_ctx"]))
    except ValueError:
        pass
    try:
        from shared.db import get_all_settings
        saved = get_all_settings()
    except Exception:
        return out
    for k, (_d, lo, hi, typ) in PARAM_SPECS.items():
        try:
            if saved.get(k) not in (None, ""):
                out[k] = min(hi, max(lo, typ(saved[k])))
        except (TypeError, ValueError):
            pass
    return out


def litellm_model_name(api_type: str, model: str) -> str:
    """Model name in LiteLLM format."""
    if api_type == "ollama":
        return f"ollama_chat/{model}"
    if api_type == "openai_compat":
        return f"openai/{model}"
    raise ValueError(f"api_type não suportado: {api_type}")


def completion_kwargs(provider: dict, model: str, messages: list[dict],
                      stream: bool = False, **extra) -> dict:
    """Arguments for `litellm.completion` (separate so it can be tested)."""
    kw = {
        "model": litellm_model_name(provider["api_type"], model),
        "messages": messages,
        "api_base": provider["base_url"],
        "stream": stream,
        "timeout": DEFAULT_CHAT_TIMEOUT,
    }
    if stream:
        kw["stream_options"] = {"include_usage": True}   # the last chunk carries the tokens (to measure tokens/s)
    if provider["api_type"] == "ollama":
        # Ollama cuts the prompt at 4k tokens by default, silently: transcripts and excerpts disappear.
        kw["num_ctx"] = ai_params()["ai_num_ctx"]
    if provider["api_type"] == "openai_compat":
        kw["api_key"] = "not-needed"   # local endpoints ignore the key, but the client requires one
    kw.update(extra)
    return kw


def chat(provider: dict, model: str, messages: list[dict], stream: bool = False, **extra):
    """Calls the model. `stream=True` returns the LiteLLM chunk iterator."""
    import litellm  # late import: heavy
    return litellm.completion(**completion_kwargs(provider, model, messages, stream, **extra))


def message_text(response) -> str:
    return (response.choices[0].message.content or "").strip()


def discover_models(provider: dict) -> list[str]:
    """Lists the models the provider's server offers (for the admin to choose)."""
    base = provider["base_url"].rstrip("/")
    if provider["api_type"] == "ollama":
        r = requests.get(f"{base}/api/tags", timeout=DISCOVER_TIMEOUT)
        r.raise_for_status()
        return sorted(m["name"] for m in r.json().get("models", []))
    r = requests.get(f"{base}/models", timeout=DISCOVER_TIMEOUT)
    r.raise_for_status()
    return sorted(m["id"] for m in r.json().get("data", []))
