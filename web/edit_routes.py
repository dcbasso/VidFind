# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Edição por plano: o modelo propõe (JSON), o servidor valida, a PESSOA aprova, o worker executa.

O modelo nunca enfileira nada. Aprovar exige sessão de navegador (não API key), para que um agente
externo não possa aprovar o próprio plano. Planos e arquivos são só do dono (alheio = 404).
"""

import os
from pathlib import Path

from flask import jsonify, Blueprint, request, send_file

from shared import ai, edits, recipes, rag, skills
from shared.db import (
    approve_edit_plan,
    count_running_jobs,
    create_edit_plan,
    delete_edit_plan,
    get_ai_model,
    get_ai_recipe,
    get_edit_plan,
    get_video_by_id,
    get_video_by_path,
    list_edit_plans,
)
from auth import load_current_user, scope_required
from ask_routes import MEILI_KEY, MEILI_URL, _pick_model

bp = Blueprint("edits", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
MAX_INSTRUCTION = 1000


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _view(p: dict) -> dict:
    p = dict(p)
    p.pop("user_id", None)
    p["output_ready"] = bool(p.get("output_path")) and p.get("job_status") == "completed"
    p.pop("output_path", None)           # caminho interno do servidor não sai pela API
    p["estimated_duration"] = edits.estimate_duration(p["plan"], p.get("video_duration") or 0)
    return p


def _plan_with_model(provider, model_name, messages, duration):
    """Pede o plano; uma única segunda tentativa devolvendo o motivo da recusa. Levanta EditError."""
    error = ""
    for attempt in range(2):
        resp = ai.chat(provider, model_name, messages, temperature=0.1)
        try:
            return edits.validate_plan(edits.extract_json(ai.message_text(resp)), duration)
        except edits.EditError as e:
            error = str(e)
            messages = messages + [{"role": "assistant", "content": ai.message_text(resp)[:2000]},
                                   {"role": "user", "content": f"Resposta recusada ({error}). Responda só o JSON válido."}]
    raise edits.EditError(error)


@bp.post("/api/edits/plan")
@scope_required("write")
def edits_plan():
    me = load_current_user()
    d = _body()
    instruction = str(d.get("instruction") or "").strip()[:MAX_INSTRUCTION]
    recipe = None
    if d.get("recipe_id") is not None:
        try:
            recipe = get_ai_recipe(int(d["recipe_id"]), me["id"])
        except (TypeError, ValueError):
            recipe = None
        if not recipe:
            return jsonify({"error": "not_found"}), 404
    if not recipe and not instruction:
        return jsonify({"error": "recipe_or_instruction_required"}), 400

    video = None
    if d.get("video_id") is not None:
        try:
            video = get_video_by_id(int(d["video_id"]))
        except (TypeError, ValueError):
            video = None
    elif d.get("video_path"):
        video = get_video_by_path(str(d["video_path"]))
    if not video:
        return jsonify({"error": "video_not_found"}), 404
    duration = float(video.get("duration") or 0)
    if duration <= 0:
        return jsonify({"error": "video_duration_unknown"}), 422

    model = _pick_model(me, d.get("model_id"))
    if not model:
        return jsonify({"error": "no_model"}), 400
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}

    try:
        segs = rag.fetch_transcript(MEILI_URL, MEILI_KEY, video.get("play_path") or video["raw_path"])
    except Exception:
        segs = []
    transcript, _ = skills.format_transcript(segs)
    messages = edits.planner_messages(recipes.to_prompt(recipe) if recipe else "", instruction,
                                      video["name"], duration, transcript)
    busy = full["provider_kind"] == "local" and count_running_jobs() > 0
    try:
        plan = _plan_with_model(provider, full["model"], messages, duration)
    except edits.EditError as e:
        return jsonify({"error": "plan_rejected", "reason": str(e)}), 422
    except Exception:
        return jsonify({"error": "model_failed"}), 502
    if edits.op_of(plan, "burn_subtitles") and not segs:
        return jsonify({"error": "plan_rejected", "reason": "no_transcript"}), 422

    saved = create_edit_plan(me["id"], video["id"], plan, instruction, recipe, model["id"])
    return jsonify({"edit": _view(saved), "queue_busy": busy}), 201


@bp.get("/api/edits")
@scope_required("read")
def edits_list():
    me = load_current_user()
    return jsonify({"edits": [_view(p) for p in list_edit_plans(me["id"])]})


@bp.get("/api/edits/<int:pid>")
@scope_required("read")
def edits_get(pid: int):
    me = load_current_user()
    p = get_edit_plan(pid, me["id"])
    return jsonify({"edit": _view(p)}) if p else (jsonify({"error": "not_found"}), 404)


@bp.post("/api/edits/<int:pid>/approve")
@scope_required("write")
def edits_approve(pid: int):
    if request.headers.get("Authorization"):
        return jsonify({"error": "approval_requires_session"}), 403
    me = load_current_user()
    cur = get_edit_plan(pid, me["id"])
    if not cur:
        return jsonify({"error": "not_found"}), 404
    p = approve_edit_plan(pid, me["id"])
    if not p:
        return jsonify({"error": "already_decided"}), 409
    return jsonify({"edit": _view(p)})


def _safe_output(path: str | None) -> Path | None:
    """Só arquivos dentro de VIDEOS_PATH/.edits."""
    if not path:
        return None
    root = (Path(VIDEOS_PATH) / ".edits").resolve()
    f = Path(path).resolve()
    return f if root in f.parents and f.is_file() else None


@bp.get("/api/edits/<int:pid>/download")
@scope_required("read")
def edits_download(pid: int):
    me = load_current_user()
    p = get_edit_plan(pid, me["id"])
    f = _safe_output(p.get("output_path")) if p and p.get("job_status") == "completed" else None
    if not f:
        return jsonify({"error": "not_found"}), 404
    return send_file(f, mimetype="video/mp4", as_attachment=request.args.get("download") == "1",
                     download_name=f.name, conditional=True)


@bp.delete("/api/edits/<int:pid>")
@scope_required("write")
def edits_delete(pid: int):
    me = load_current_user()
    if not get_edit_plan(pid, me["id"]):
        return jsonify({"error": "not_found"}), 404
    ok, path = delete_edit_plan(pid, me["id"])
    if not ok:
        return jsonify({"error": "in_progress"}), 409
    f = _safe_output(path)
    if f:
        try:
            f.unlink()
            f.parent.rmdir()
        except OSError:
            pass
    return jsonify({"ok": True})
