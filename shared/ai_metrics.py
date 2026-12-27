# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Measurement of model calls: response time, tokens and tokens/s.

Each request to the assistant becomes a row in `ai_metrics` (and a log line).
Stores no question or answer, only numbers. A failure to write never brings the answer down.

- `ttft_ms`: time to first token (streaming only; includes reading the prompt).
- `tokens_per_sec`: generated tokens ÷ time generating. In streaming it counts from the 1st token
  to the end (pure generation speed). Without streaming (agent, scripts) model loading
  and prompt reading cannot be separated from generation: only time and
  tokens remain, **without** tokens/s (a misleading number would be worse than none).
- If the server does not report usage, tokens are estimated from the chunks received
  (`estimated = 1`).
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("vidfind.ai")
log.setLevel(logging.INFO)
if not log.handlers:      # gunicorn/flask do not enable INFO by default: without this the line vanishes from `docker logs`
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    log.addHandler(_h)
    log.propagate = False


def usage_of(obj) -> tuple[int, int]:
    """(prompt_tokens, completion_tokens) of a LiteLLM response or chunk; (0, 0) if absent."""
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
        self.llm_s = 0.0            # time inside non-streaming calls
        self.calls = 0
        self._done = False

    # streaming ---------------------------------------------------------------
    def token(self, chunk=None) -> None:
        """Call for each piece of text received (and pass the chunk, which may carry the usage)."""
        if self.t_first is None:
            self.t_first = time.perf_counter()
        self.chunks += 1
        if chunk is not None:
            self.usage(chunk)

    def usage(self, obj) -> None:
        p, c = usage_of(obj)
        if p or c:      # usage comes accumulated in the final chunk: keep the largest, do not add
            self.prompt_tokens = max(self.prompt_tokens, p)
            self.completion_tokens = max(self.completion_tokens, c)

    # non-streaming ------------------------------------------------------------
    def wrap(self, chat_fn):
        """Wraps the agent's/skills' `chat_fn(messages, tools)`: adds up time and usage of each call."""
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

    # closing -----------------------------------------------------------------
    def finish(self, status: str = "ok") -> dict:
        """Computes, saves and logs (only once). Returns the summary for the `done` event."""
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
        log.info("ai kind=%s model=%s status=%s total_ms=%s ttft_ms=%s prompt_tok=%s out_tok=%s tok_s=%s est=%s calls=%s busy=%s",
                 self.kind, self.model, status, total_ms, ttft_ms, m["prompt_tokens"], m["completion_tokens"],
                 tps, estimated, m["calls"], int(self.queue_busy))
        try:
            from shared.db import add_ai_metric
            add_ai_metric({**m, "user_id": self.user_id, "model_id": self.model_id, "model": self.model,
                           "conversation_id": self.conversation_id, "queue_busy": int(self.queue_busy)},
                          db_path=self.db_path)
        except Exception:
            log.exception("could not save the AI metric")
        return m
