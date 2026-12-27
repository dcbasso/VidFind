"""Custom fields API. Define: admin. Fill in and ask for suggestions: write scope."""

from __future__ import annotations

import requests
from flask import Blueprint, jsonify, request

from ask_routes import MEILI_KEY, MEILI_URL, _pick_model
from auth import admin_required, load_current_user, login_required, scope_required
from shared import ai, ai_metrics, fields, rag, skills
from shared.db import count_running_jobs, get_ai_model, get_video_by_path

bp = Blueprint("fields", __name__)

SCENES_INDEX = "video_scenes"


@bp.errorhandler(fields.FieldError)
def _error(e):
    return jsonify({"error": e.code}), e.status


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _video(path) -> dict:
    video = get_video_by_path(str(path or "").strip()) if path else None
    if not video:
        raise fields.FieldError("video_not_found", 404)
    return video


@bp.get("/api/fields")
@login_required
def field_list():
    return jsonify({"fields": fields.definitions()})


@bp.post("/api/fields")
@admin_required
def field_create():
    d = _body()
    return jsonify({"field": fields.create(d.get("name"), d.get("type"), d.get("options"), d.get("collection_id"))}), 201


@bp.patch("/api/fields/<int:field_id>")
@admin_required
def field_update(field_id: int):
    d = _body()
    return jsonify({"field": fields.update(field_id, d.get("name"), d.get("options"))})


@bp.delete("/api/fields/<int:field_id>")
@admin_required
def field_delete(field_id: int):
    fields.delete(field_id)
    return jsonify({"ok": True})


@bp.get("/api/fields/search")
@login_required
def field_search():
    return jsonify({"results": fields.search(request.args.get("q", ""), request.args.get("folder", ""))})


@bp.get("/api/video/fields")
@login_required
def video_fields():
    return jsonify({"fields": fields.for_video(_video(request.args.get("video_path")))})


@bp.put("/api/video/fields")
@scope_required("write")
def video_fields_save():
    d = _body()
    video = _video(d.get("video_path"))
    fields.save(video, d.get("values"), load_current_user()["id"], d.get("from_ai") or ())
    return jsonify({"fields": fields.for_video(video)})


def _scene_text(video_path: str, limit: int) -> str:
    """Scene descriptions, in order. Without the index, the suggestion goes on with the speech only."""
    quoted = video_path.replace("\\", "\\\\").replace('"', '\\"')
    try:
        r = requests.post(f"{MEILI_URL}/indexes/{SCENES_INDEX}/search",
                          headers={"Authorization": f"Bearer {MEILI_KEY}"}, timeout=15,
                          json={"q": "", "limit": 300, "filter": f'video_path = "{quoted}"',
                                "sort": ["start:asc"], "attributesToRetrieve": ["description", "text"]})
        r.raise_for_status()
        hits = r.json().get("hits", [])
    except Exception:
        return ""
    return "\n".join(str(h.get("description") or h.get("text") or "") for h in hits)[:limit]


@bp.post("/api/video/fields/suggest")
@scope_required("write")
def video_fields_suggest():
    """Saves nothing: returns the proposed values for the person to check and save."""
    d = _body()
    video = _video(d.get("video_path"))
    me = load_current_user()
    targets = fields.for_video(video)
    if not targets:
        raise fields.FieldError("no_fields", 409)
    model = _pick_model(me, d.get("model_id"))
    if not model:
        raise fields.FieldError("no_model")
    path = video["play_path"]
    budget = max(2000, (ai.ai_params()["ai_num_ctx"] - 2000) * 3)     # ~3 characters per token
    try:
        segments = rag.fetch_transcript(MEILI_URL, MEILI_KEY, path)
    except Exception:
        segments = []
    speech = skills.format_transcript(segments)[0][: budget * 2 // 3]
    scenes = _scene_text(path, budget - len(speech))
    if not speech and not scenes:
        raise fields.FieldError("no_content", 422)
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    meter = ai_metrics.Meter("fields_suggest", me["id"], model["id"], full["model"],
                             queue_busy=full["provider_kind"] == "local" and count_running_jobs() > 0)
    try:
        reply = meter.wrap(ai.chat)(provider, full["model"], fields.messages(video["name"], targets, speech, scenes),
                                    temperature=0.1)
        suggestions = fields.parse(ai.message_text(reply), targets)
    except fields.FieldError:
        meter.finish("error")
        raise
    except Exception:
        meter.finish("error")
        return jsonify({"error": "model_failed"}), 502
    meter.finish("ok")
    return jsonify({"suggestions": suggestions, "model": full["model"]})
