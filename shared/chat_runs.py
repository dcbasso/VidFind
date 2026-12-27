# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Assistant answers in progress.

Generation runs in its own thread, not on the connection: whoever changes screens reattaches the same event stream
(GET /api/ai/conversations/<id>/stream) and the answer is saved even if nobody is listening.
It stays in memory because `web` is a single process; restarting the container loses what was halfway."""

from __future__ import annotations

import json
import logging
import threading
import time

KEEP_SECONDS = 600          # how long the stream of a finished answer can still be re-read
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
    """Consumes the SSE event generator in a thread. False if the conversation is already answering."""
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
    """The events since the beginning and then the new ones, until it ends. None if there is nothing to follow."""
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
                yield ": ping\n\n"          # keeps the connection alive while the model thinks

    return stream()


def forget(conv_id: int) -> None:
    _runs.pop(conv_id, None)
