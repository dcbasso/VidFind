# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Camada de provedores de IA (LLM de chat) sobre o LiteLLM.

Hoje só provedores *locais* (Ollama e endpoints OpenAI-compatíveis: LM Studio,
vLLM, llama.cpp). O campo `kind` (local/remote) já existe no banco; provedores
remotos (Claude/OpenAI/Gemini) entram depois, junto com o armazenamento seguro
de chaves. O LiteLLM é importado sob demanda para não pesar no boot do `web`.
"""

from __future__ import annotations

import os

import requests

DISCOVER_TIMEOUT = 8
DEFAULT_CHAT_TIMEOUT = 600


# Parâmetros ajustáveis pelo admin (tabela `settings`); sem valor salvo valem estes padrões.
PARAM_SPECS = {   # chave: (padrão, mínimo, máximo, tipo)
    "ai_num_ctx": (8192, 2048, 131072, int),
    "ai_temperature_ask": (0.2, 0.0, 1.0, float),
    "ai_temperature_skill": (0.3, 0.0, 1.0, float),
    "ai_agent_max_steps": (5, 1, 8, int),
}


def ai_params() -> dict:
    """Parâmetros efetivos: configuração do admin > variável de ambiente (num_ctx) > padrão."""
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
    """Nome do modelo no formato do LiteLLM."""
    if api_type == "ollama":
        return f"ollama_chat/{model}"
    if api_type == "openai_compat":
        return f"openai/{model}"
    raise ValueError(f"api_type não suportado: {api_type}")


def completion_kwargs(provider: dict, model: str, messages: list[dict],
                      stream: bool = False, **extra) -> dict:
    """Argumentos para `litellm.completion` (separado para ser testável)."""
    kw = {
        "model": litellm_model_name(provider["api_type"], model),
        "messages": messages,
        "api_base": provider["base_url"],
        "stream": stream,
        "timeout": DEFAULT_CHAT_TIMEOUT,
    }
    if stream:
        kw["stream_options"] = {"include_usage": True}   # último chunk traz os tokens (p/ medir tokens/s)
    if provider["api_type"] == "ollama":
        # O Ollama corta o prompt em 4k tokens por padrão, em silêncio: transcrições e trechos somem.
        kw["num_ctx"] = ai_params()["ai_num_ctx"]
    if provider["api_type"] == "openai_compat":
        kw["api_key"] = "not-needed"   # endpoints locais ignoram a chave, mas o cliente exige uma
    kw.update(extra)
    return kw


def chat(provider: dict, model: str, messages: list[dict], stream: bool = False, **extra):
    """Chama o modelo. `stream=True` devolve o iterador de chunks do LiteLLM."""
    import litellm  # import tardio: pesado
    return litellm.completion(**completion_kwargs(provider, model, messages, stream, **extra))


def message_text(response) -> str:
    return (response.choices[0].message.content or "").strip()


def discover_models(provider: dict) -> list[str]:
    """Lista os modelos que o servidor do provedor oferece (para o admin escolher)."""
    base = provider["base_url"].rstrip("/")
    if provider["api_type"] == "ollama":
        r = requests.get(f"{base}/api/tags", timeout=DISCOVER_TIMEOUT)
        r.raise_for_status()
        return sorted(m["name"] for m in r.json().get("models", []))
    r = requests.get(f"{base}/models", timeout=DISCOVER_TIMEOUT)
    r.raise_for_status()
    return sorted(m["id"] for m in r.json().get("data", []))
