# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Medição das chamadas ao modelo: tempo de resposta, tokens e tokens/s.

Cada pedido ao assistente vira uma linha em `ai_metrics` (e uma linha de log).
Não guarda pergunta nem resposta, só números. Falha ao gravar nunca derruba a resposta.

- `ttft_ms`: tempo até o primeiro token (só streaming; inclui a leitura do prompt).
- `tokens_per_sec`: tokens gerados ÷ tempo gerando. No streaming conta do 1º token
  ao fim (velocidade de geração pura). Sem streaming (agente, scripts) não dá para
  separar carregamento do modelo e leitura do prompt da geração: ficam só tempo e
  tokens, **sem** tokens/s (um número enganoso seria pior que nenhum).
- Se o servidor não informar o uso, os tokens são estimados pelos pedaços recebidos
  (`estimated = 1`).
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("vidfind.ai")
log.setLevel(logging.INFO)
if not log.handlers:      # o gunicorn/flask não ligam INFO por padrão: sem isto a linha some do `docker logs`
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.propagate = False


def usage_of(obj) -> tuple[int, int]:
    """(prompt_tokens, completion_tokens) de uma resposta ou chunk do LiteLLM; (0, 0) se ausente."""
    u = getattr(obj, "usage", None)
    if u is None and isinstance(obj, dict):
        u = obj.get("usage")
    if not u:
        return 0, 0
    get = (lambda k: u.get(k)) if isinstance(u, dict) else (lambda k: getattr(u, k, None))
    return int(get("prompt_tokens") or 0), int(get("completion_tokens") or 0)


class Meter:
    def __init__(self, kind: str, user_id: int | None, model_id: int | None, model: str,
                 conversation_id: int | None = None, queue_busy: bool = False, db_path: str | None = None):
        self.kind, self.user_id, self.model_id, self.model = kind, user_id, model_id, model
        self.conversation_id, self.queue_busy, self.db_path = conversation_id, queue_busy, db_path
        self.t0 = time.perf_counter()
        self.t_first: float | None = None
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.chunks = 0
        self.llm_s = 0.0            # tempo dentro de chamadas sem streaming
        self.calls = 0
        self._done = False

    # streaming ---------------------------------------------------------------
    def token(self, chunk=None) -> None:
        """Chame a cada pedaço de texto recebido (e passe o chunk, que pode trazer o uso)."""
        if self.t_first is None:
            self.t_first = time.perf_counter()
        self.chunks += 1
        if chunk is not None:
            self.usage(chunk)

    def usage(self, obj) -> None:
        p, c = usage_of(obj)
        if p or c:      # o uso vem acumulado no chunk final: guarda o maior, não soma
            self.prompt_tokens = max(self.prompt_tokens, p)
            self.completion_tokens = max(self.completion_tokens, c)

    # sem streaming -----------------------------------------------------------
    def wrap(self, chat_fn):
        """Envolve o `chat_fn(messages, tools)` do agente/skills: soma tempo e uso de cada chamada."""
        def inner(*a, **kw):
            t = time.perf_counter()
            try:
                resp = chat_fn(*a, **kw)
            finally:
                self.llm_s += time.perf_counter() - t
                self.calls += 1
            p, c = usage_of(resp)
            self.prompt_tokens += p
            self.completion_tokens += c
            return resp
        return inner

    # fechamento --------------------------------------------------------------
    def finish(self, status: str = "ok") -> dict:
        """Calcula, grava e loga (uma vez só). Devolve o resumo para o evento `done`."""
        now = time.perf_counter()
        total_ms = int((now - self.t0) * 1000)
        ttft_ms = int((self.t_first - self.t0) * 1000) if self.t_first else None
        estimated = 0
        tokens = self.completion_tokens
        if not tokens and self.chunks:
            tokens, estimated = self.chunks, 1
        gen_s = (now - self.t_first) if self.t_first else 0
        tps = round(tokens / gen_s, 2) if tokens and gen_s > 0.05 else None
        m = {
            "kind": self.kind, "status": status, "total_ms": total_ms, "ttft_ms": ttft_ms,
            "prompt_tokens": self.prompt_tokens or None, "completion_tokens": tokens or None,
            "tokens_per_sec": tps, "estimated": estimated, "calls": self.calls or (1 if self.chunks else 0),
        }
        if self._done:
            return m
        self._done = True
        log.info("ia kind=%s model=%s status=%s total_ms=%s ttft_ms=%s prompt_tok=%s out_tok=%s tok_s=%s est=%s calls=%s busy=%s",
                 self.kind, self.model, status, total_ms, ttft_ms, m["prompt_tokens"], m["completion_tokens"],
                 tps, estimated, m["calls"], int(self.queue_busy))
        try:
            from shared.db import add_ai_metric
            add_ai_metric({**m, "user_id": self.user_id, "model_id": self.model_id, "model": self.model,
                           "conversation_id": self.conversation_id, "queue_busy": int(self.queue_busy)},
                          db_path=self.db_path)
        except Exception:
            log.exception("não foi possível gravar a métrica de IA")
        return m
