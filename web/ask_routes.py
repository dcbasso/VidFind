# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""POST /api/ask — questions about the archive (RAG, SSE answer) and conversations per user."""

import json
import os
import time

from flask import Blueprint, Response, jsonify, request

from shared import agent as agent_mod, ai, chat_runs, rag
from shared.ai_metrics import Meter
from shared.db import (
    add_ai_message,
    count_running_jobs,
    create_ai_conversation,
    delete_ai_conversation,
    get_ai_conversation,
    get_ai_model,
    get_user_prefs,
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
    """Requested model, as long as it is allowed for the role; without a request, the role's default."""
    allowed = list_ai_models_for_role(me["role"])
    if not allowed:
        return None
    if model_id is None:
        return allowed[0]
    return next((m for m in allowed if m["id"] == model_id), None)


def stream_run(conv_id: int, events=None):
    """Starts (with `events`) or reattaches the answer of a conversation, in SSE."""
    if events is not None and not chat_runs.start(conv_id, events):
        return jsonify({"error": "busy"}), 409
    stream = chat_runs.follow(conv_id)
    if stream is None:
        return jsonify({"error": "not_running"}), 404
    return Response(stream, mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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
    lang = d.get("lang") if d.get("lang") in ("pt", "en", "es") else get_user_prefs(me["id"])["lang"] or "en"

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
    if chat_runs.is_running(conv["id"]):
        return jsonify({"error": "busy"}), 409
    history = conv["messages"]
    video_path = str(d.get("video_path") or "").strip()[:500]
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    is_local = full["provider_kind"] == "local"
    busy = is_local and count_running_jobs() > 0

    use_agent = d.get("agent") is True
    debug = get_user_prefs(me["id"])["debug"]
    params = ai.ai_params()

    def debug_info(m: dict, **extra) -> dict | None:
        """Only goes to the screen of those who turned debug mode on in the profile."""
        if not debug:
            return None
        return {"model": full["model"], "provider": full["provider_kind"], "queue_busy": busy,
                "num_ctx": params["ai_num_ctx"], **extra}

    def generate_agent():
        yield _sse("meta", {
            "conversation_id": conv["id"], "agent": True, "queue_busy": busy,
            "model": {"id": model["id"], "label": model.get("label"), "kind": full["provider_kind"]},
        })
        ctx = agent_mod.Context(MEILI_URL, MEILI_KEY, folder)
        meter = Meter("agent", me["id"], model["id"], full["model"], conv["id"], busy)

        @meter.wrap
        def chat_fn(messages, tools):
            extra = {"tools": tools} if tools else {}
            return ai.chat(provider, full["model"], messages, stream=False, temperature=params["ai_temperature_ask"], **extra)

        text = ""
        tools_used = []
        try:
            seen = agent_mod.video_context(ctx, video_path) if video_path else ""
            for kind, payload in agent_mod.run_agent(chat_fn, ctx, history, question, params["ai_agent_max_steps"], seen, lang):
                if kind == "tool":
                    tools_used.append(payload.get("name"))
                    yield _sse("tool", payload)
                else:
                    text = payload
        except Exception:
            meter.finish("error")
            if tools_used:
                yield _sse("error", {"error": "model_failed"})
            else:
                yield from generate()            # model without tool support: plain search
            return
        answer, cited = rag.validate_citations(agent_mod.drop_listed_names(text, ctx.listed), ctx.pool)
        if ctx.listed:
            cited = cited + [ctx.listed]
        add_ai_message(conv["id"], "assistant", answer, model["id"], cited)
        m = meter.finish()
        yield _sse("done", {"answer": answer, "sources": cited, "metrics": m,
                            "debug": debug_info(m, tools=tools_used, max_steps=params["ai_agent_max_steps"])})

    def generate():
        yield _sse("meta", {
            "conversation_id": conv["id"],
            "model": {"id": model["id"], "label": model.get("label"), "kind": full["provider_kind"]},
            "queue_busy": busy,
        })
        trace: list = []
        t_search = time.perf_counter()
        try:
            snippets = rag.retrieve(MEILI_URL, MEILI_KEY, question, folder, trace=trace)
        except Exception:
            yield _sse("error", {"error": "search_failed"})
            return
        search_ms = int((time.perf_counter() - t_search) * 1000)
        yield _sse("sources", {"sources": snippets})

        parts: list[str] = []
        meter = Meter("ask", me["id"], model["id"], full["model"], conv["id"], busy)
        try:
            stream = ai.chat(provider, full["model"], rag.build_messages(question, snippets, history, lang),
                             stream=True, temperature=params["ai_temperature_ask"])
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if chunk.choices is not None and not chunk.choices:
                    meter.usage(chunk)          # final chunk with the usage only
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
        m = meter.finish()
        yield _sse("done", {"answer": answer, "sources": cited, "metrics": m,
                            "debug": debug_info(m, search_ms=search_ms, snippets=len(snippets), queries=trace,
                                                cited=len(cited))})

    add_ai_message(conv["id"], "user", question)          # saved already: shows up on any screen
    return stream_run(conv["id"], generate_agent() if use_agent else generate())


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
    return jsonify({"conversation": {**conv, "running": chat_runs.is_running(conv_id)}})


@bp.get("/api/ai/conversations/<int:conv_id>/stream")
@login_required
def conversation_stream(conv_id: int):
    if not get_ai_conversation(conv_id, load_current_user()["id"]):
        return jsonify({"error": "not_found"}), 404
    return stream_run(conv_id)


@bp.delete("/api/ai/conversations/<int:conv_id>")
@login_required
def conversation_delete(conv_id: int):
    if not delete_ai_conversation(conv_id, load_current_user()["id"]):
        return jsonify({"error": "not_found"}), 404
    chat_runs.forget(conv_id)
    return jsonify({"ok": True})
