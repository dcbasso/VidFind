# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Content skills: the admin imports/reviews/activates; users run them on a video's transcript."""

import json
import sqlite3

from flask import Blueprint, jsonify, request

from shared import ai, chat_runs, rag, sandbox, skill_exec, skills
from shared.ai_metrics import Meter
from shared.db import (
    add_ai_message,
    count_running_jobs,
    create_ai_conversation,
    create_ai_skill,
    delete_ai_skill,
    get_ai_conversation,
    get_ai_model,
    get_ai_skill,
    get_user_prefs,
    list_ai_skills,
    update_ai_skill,
)
from shared.messages import message
from auth import admin_required, load_current_user, login_required
from ask_routes import MEILI_KEY, MEILI_URL, _pick_model, _sse, stream_run

bp = Blueprint("skills", __name__)

STATUSES = ("pending", "active", "disabled")


def _body() -> dict:
    return request.get_json(silent=True) or {}


@bp.get("/api/skills")
@login_required
def skills_for_me():
    me = load_current_user()
    return jsonify({"skills": [
        {"id": s["id"], "name": s["name"], "description": s["description"]}
        for s in list_ai_skills(role=me["role"])]})


@bp.get("/api/skills/all")
@admin_required
def skills_all():
    return jsonify({"skills": list_ai_skills()})


@bp.get("/api/skills/<int:sid>")
@admin_required
def skill_detail(sid: int):
    s = get_ai_skill(sid)
    return (jsonify({"skill": s}) if s else (jsonify({"error": "not_found"}), 404))


@bp.post("/api/skills/import")
@admin_required
def skill_import():
    try:
        if request.files.get("file"):
            data = request.files["file"].read(skills.MAX_ZIP_BYTES + 1)
            parsed, source, url = skills.read_zip(data), "zip", ""
        else:
            d = _body()
            if d.get("url"):
                parsed = skills.fetch_url(str(d["url"]))
                source, url = "url", parsed.get("source_url", "")
            elif d.get("text"):
                parsed, source, url = skills.parse_skill_md(str(d["text"])[: skills.MAX_SKILL_BYTES]), "paste", ""
            else:
                return jsonify({"error": "invalid_skill", "detail": message("skill_no_input")}), 400
    except skills.SkillError as e:
        return jsonify({"error": "invalid_skill", "detail": str(e)}), 400
    try:
        s = create_ai_skill(parsed["name"], parsed["description"], parsed["body"], parsed["license"],
                            source, url, parsed.get("has_scripts", False), parsed.get("files"), parsed.get("script_files"))
    except sqlite3.IntegrityError:
        return jsonify({"error": "name_taken"}), 409
    return jsonify({"skill": s}), 201


@bp.patch("/api/skills/<int:sid>")
@admin_required
def skill_update(sid: int):
    cur = get_ai_skill(sid)
    if not cur:
        return jsonify({"error": "not_found"}), 404
    d = _body()
    status = d.get("status")
    if status is not None and status not in STATUSES:
        return jsonify({"error": "invalid_status"}), 400
    if status == "active":
        if cur["has_scripts"]:
            # the admin must have seen the scripts (the screen shows the code) and said they accept
            if d.get("confirm_scripts") is not True:
                return jsonify({"error": "confirm_scripts"}), 409
            if cur["scripts"] and not sandbox.available():
                return jsonify({"error": "sandbox_unavailable"}), 409
        if not str(d.get("body", cur["body"])).strip():
            return jsonify({"error": "empty_body"}), 400
    body = d.get("body")
    return jsonify({"skill": update_ai_skill(
        sid,
        description=str(d["description"]) if "description" in d else None,
        body=str(body) if body is not None else None,
        roles=d.get("roles"),
        status=status,
    )})


@bp.get("/api/sandbox/status")
@admin_required
def sandbox_status():
    return jsonify({"available": sandbox.available()})


@bp.post("/api/skills/<int:sid>/suggest")
@admin_required
def skill_suggest(sid: int):
    s = get_ai_skill(sid)
    if not s:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"body": skills.suggest_trim(s["original_body"])})


@bp.delete("/api/skills/<int:sid>")
@admin_required
def skill_delete(sid: int):
    return (jsonify({"ok": True}) if delete_ai_skill(sid) else (jsonify({"error": "not_found"}), 404))


@bp.post("/api/skills/<int:sid>/run")
@login_required
def skill_run(sid: int):
    me = load_current_user()
    skill = get_ai_skill(sid)
    if not skill or skill["status"] != "active" or me["role"] not in skill["roles"]:
        return jsonify({"error": "not_found"}), 404
    d = _body()
    video_path = str(d.get("video_path", "")).strip()
    instruction = str(d.get("instruction", "")).strip()[:1000]
    if not video_path:
        return jsonify({"error": "invalid_video"}), 400
    model = _pick_model(me, d.get("model_id"))
    if not model:
        return jsonify({"error": "no_model"}), 400
    try:
        segments = rag.fetch_transcript(MEILI_URL, MEILI_KEY, video_path)
    except Exception:
        return jsonify({"error": "search_failed"}), 502
    script_mode = bool(skill.get("scripts"))
    if script_mode and not sandbox.available():
        return jsonify({"error": "sandbox_unavailable"}), 503
    transcript, truncated = skills.format_transcript(segments)
    if not transcript:
        return jsonify({"error": "no_transcript"}), 404
    video_name = segments[0].get("video_name") or video_path.rsplit("/", 1)[-1]

    conv_id = d.get("conversation_id")
    if conv_id is not None:
        try:
            conv = get_ai_conversation(int(conv_id), me["id"])
        except (TypeError, ValueError):
            conv = None
        if not conv:
            return jsonify({"error": "not_found"}), 404
    else:
        conv = create_ai_conversation(me["id"], f'{skill["name"]} · {video_name}')

    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    busy = full["provider_kind"] == "local" and count_running_jobs() > 0
    lang = d.get("lang") if d.get("lang") in ("pt", "en", "es") else get_user_prefs(me["id"])["lang"] or "en"
    messages = (skill_exec.build_messages if script_mode else skills.build_messages)(skill, video_name, transcript, instruction, lang)
    label = f'{skill["name"]} · {video_name}' + (f" — {instruction}" if instruction else "")

    def generate():
        yield _sse("meta", {
            "conversation_id": conv["id"], "queue_busy": busy, "truncated": truncated,
            "model": {"id": model["id"], "label": model.get("label"), "kind": full["provider_kind"]},
        })
        meter = Meter("skill", me["id"], model["id"], full["model"], conv["id"], busy)
        if script_mode:
            @meter.wrap
            def chat_fn(msgs, tools):
                extra = {"tools": tools} if tools else {}
                return ai.chat(provider, full["model"], msgs, stream=False, temperature=0.2, **extra)
            try:
                for kind, payload in skill_exec.run_skill(chat_fn, skill, messages, transcript, instruction):
                    if kind == "tool":
                        yield _sse("tool", payload)
                    else:
                        answer = payload or message("skill_no_content")
            except Exception:
                meter.finish("error")
                yield _sse("error", {"error": "model_failed"})
                return
            add_ai_message(conv["id"], "assistant", answer, model["id"])
            yield _sse("token", {"text": answer})
            yield _sse("done", {"answer": answer, "sources": [], "metrics": meter.finish()})
            return
        parts = []
        try:
            for chunk in ai.chat(provider, full["model"], messages, stream=True, temperature=ai.ai_params()["ai_temperature_skill"]):
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if not chunk.choices:
                    meter.usage(chunk)
                if delta:
                    parts.append(delta)
                    meter.token(chunk)
                    yield _sse("token", {"text": delta})
        except Exception:
            meter.finish("error")
            yield _sse("error", {"error": "model_failed"})
            return
        answer = "".join(parts).strip()
        add_ai_message(conv["id"], "assistant", answer, model["id"])
        yield _sse("done", {"answer": answer, "sources": [], "metrics": meter.finish()})

    if chat_runs.is_running(conv["id"]):
        return jsonify({"error": "busy"}), 409
    add_ai_message(conv["id"], "user", label)
    return stream_run(conv["id"], generate())
