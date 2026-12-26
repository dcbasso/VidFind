# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Respostas do assistente em andamento.

A geração roda numa thread própria, não na conexão: quem muda de tela reata o mesmo fluxo de eventos
(GET /api/ai/conversations/<id>/stream) e a resposta é gravada mesmo que ninguém esteja ouvindo.
Fica em memória porque o `web` é um processo só; reiniciar o contêiner perde o que estava a meio."""

from __future__ import annotations

import json
import logging
import threading
import time

KEEP_SECONDS = 600          # quanto tempo o fluxo de uma resposta pronta ainda pode ser relido
PING_SECONDS = 15
_runs: dict[int, "_Run"] = {}
_lock = threading.Lock()


class _Run:
    def __init__(self):
        self.chunks: list[str] = []
        self.done_at: float | None = None
        self.cond = threading.Condition()

    def push(self, chunk: str | None = None, done: bool = False) -> None:
        with self.cond:
            if chunk is not None:
                self.chunks.append(chunk)
            if done:
                self.done_at = time.monotonic()
            self.cond.notify_all()


def is_running(conv_id: int) -> bool:
    run = _runs.get(conv_id)
    return bool(run and run.done_at is None)


def start(conv_id: int, events) -> bool:
    """Consome o gerador de eventos SSE numa thread. False se a conversa já está respondendo."""
    with _lock:
        now = time.monotonic()
        for key in [k for k, r in _runs.items() if r.done_at and now - r.done_at > KEEP_SECONDS]:
            del _runs[key]
        if is_running(conv_id):
            return False
        run = _runs[conv_id] = _Run()

    def work():
        try:
            for chunk in events:
                run.push(chunk)
        except Exception:
            logging.getLogger(__name__).exception("resposta do assistente falhou")
            run.push(f"event: error\ndata: {json.dumps({'error': 'model_failed'})}\n\n")
        finally:
            run.push(done=True)

    threading.Thread(target=work, daemon=True, name=f"chat-{conv_id}").start()
    return True


def follow(conv_id: int):
    """Os eventos desde o começo e depois os novos, até acabar. None se não há o que seguir."""
    run = _runs.get(conv_id)
    if not run:
        return None

    def stream():
        sent = 0
        while True:
            with run.cond:
                if sent >= len(run.chunks) and run.done_at is None:
                    run.cond.wait(PING_SECONDS)
                new, done = run.chunks[sent:], run.done_at is not None
            yield from new
            sent += len(new)
            if done and sent >= len(run.chunks):
                return
            if not new:
                yield ": ping\n\n"          # mantém a conexão viva enquanto o modelo pensa

    return stream()


def forget(conv_id: int) -> None:
    _runs.pop(conv_id, None)
