# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""POST /api/ask — perguntas sobre o acervo (RAG, resposta em SSE) e conversas por usuário."""

import json
import os

from flask import Blueprint, Response, jsonify, request

from shared import agent as agent_mod, ai, rag
from shared.ai_metrics import Meter
from shared.db import (
    add_ai_message,
    count_running_jobs,
    create_ai_conversation,
    delete_ai_conversation,
    get_ai_conversation,
    get_ai_model,
    list_ai_conversations,
    list_ai_models_for_role,
)
from auth import load_current_user, login_required

bp = Blueprint("ask", __name__)

MEILI_URL = os.environ.get("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY = os.environ.get("MEILI_KEY", "changeme123")
MAX_QUESTION = 1000


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _pick_model(me: dict, model_id):
    """Modelo pedido, desde que liberado para o perfil; sem pedido, o padrão do perfil."""
    allowed = list_ai_models_for_role(me["role"])
    if not allowed:
        return None
    if model_id is None:
        return allowed[0]
    return next((m for m in allowed if m["id"] == model_id), None)


@bp.post("/api/ask")
@login_required
def ask():
    me = load_current_user()
    d = request.get_json(silent=True) or {}
    question = str(d.get("question", "")).strip()
    if not question or len(question) > MAX_QUESTION:
        return jsonify({"error": "invalid_question"}), 400
    model = _pick_model(me, d.get("model_id"))
    if not model:
        return jsonify({"error": "no_model"}), 400
    folder = str(d.get("folder", "")).strip()

    conv_id = d.get("conversation_id")
    if conv_id is not None:
        try:
            conv = get_ai_conversation(int(conv_id), me["id"])
        except (TypeError, ValueError):
            conv = None
        if not conv:
            return jsonify({"error": "not_found"}), 404
    else:
        conv = create_ai_conversation(me["id"], question)
        conv["messages"] = []
    history = conv["messages"]
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    is_local = full["provider_kind"] == "local"
    busy = is_local and count_running_jobs() > 0

    use_agent = d.get("agent") is True

    def generate_agent():
        yield _sse("meta", {
            "conversation_id": conv["id"], "agent": True, "queue_busy": busy,
            "model": {"id": model["id"], "label": model.get("label"), "kind": full["provider_kind"]},
        })
        add_ai_message(conv["id"], "user", question)
        ctx = agent_mod.Context(MEILI_URL, MEILI_KEY, folder)
        meter = Meter("agent", me["id"], model["id"], full["model"], conv["id"], busy)

        @meter.wrap
        def chat_fn(messages, tools):
            extra = {"tools": tools} if tools else {}
            return ai.chat(provider, full["model"], messages, stream=False, temperature=0.2, **extra)

        text = ""
        try:
            for kind, payload in agent_mod.run_agent(chat_fn, ctx, history, question):
                if kind == "tool":
                    yield _sse("tool", payload)
                else:
                    text = payload
        except Exception:
            meter.finish("error")
            yield _sse("error", {"error": "model_failed"})
            return
        answer, cited = rag.validate_citations(text, ctx.pool)
        add_ai_message(conv["id"], "assistant", answer, model["id"], cited)
        yield _sse("done", {"answer": answer, "sources": cited, "metrics": meter.finish()})

    def generate():
        yield _sse("meta", {
            "conversation_id": conv["id"],
            "model": {"id": model["id"], "label": model.get("label"), "kind": full["provider_kind"]},
            "queue_busy": busy,
        })
        try:
            snippets = rag.retrieve(MEILI_URL, MEILI_KEY, question, folder)
        except Exception:
            yield _sse("error", {"error": "search_failed"})
            return
        yield _sse("sources", {"sources": snippets})
        add_ai_message(conv["id"], "user", question)

        parts: list[str] = []
        meter = Meter("ask", me["id"], model["id"], full["model"], conv["id"], busy)
        try:
            stream = ai.chat(provider, full["model"], rag.build_messages(question, snippets, history),
                             stream=True, temperature=0.2)
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if chunk.choices is not None and not chunk.choices:
                    meter.usage(chunk)          # chunk final só com o uso
                if delta:
                    parts.append(delta)
                    meter.token(chunk)
                    yield _sse("token", {"text": delta})
        except Exception:
            meter.finish("error")
            yield _sse("error", {"error": "model_failed"})
            return

        answer, cited = rag.validate_citations("".join(parts), snippets)
        add_ai_message(conv["id"], "assistant", answer, model["id"], cited)
        yield _sse("done", {"answer": answer, "sources": cited, "metrics": meter.finish()})

    return Response(generate_agent() if use_agent else generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@bp.get("/api/ai/conversations")
@login_required
def conversations_list():
    return jsonify({"conversations": list_ai_conversations(load_current_user()["id"])})


@bp.get("/api/ai/conversations/<int:conv_id>")
@login_required
def conversation_get(conv_id: int):
    conv = get_ai_conversation(conv_id, load_current_user()["id"])
    if not conv:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"conversation": conv})


@bp.delete("/api/ai/conversations/<int:conv_id>")
@login_required
def conversation_delete(conv_id: int):
    if not delete_ai_conversation(conv_id, load_current_user()["id"]):
        return jsonify({"error": "not_found"}), 404
    return jsonify({"ok": True})
