# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Plan-based editing: the model proposes (JSON), the server validates, the PERSON approves, the worker runs.

The model never queues anything. Approving requires a browser session (not an API key), so that an external
agent cannot approve its own plan. Plans and files belong to the owner only (someone else's = 404).
"""

import json
import os
import re
import shutil
import unicodedata
import uuid
from pathlib import Path

from flask import jsonify, Blueprint, request, send_file

from shared.media import is_audio, is_image
from shared import ai, ai_metrics, cut_suggest, edits, recipes, rag, skills, upscaling
from shared.collections_registry import key_of
from shared.media import probe_video, sanitize_rel_folder
from shared.db import (
    adjust_edit_proposal,
    approve_edit_plan,
    claim_edit_output,
    create_job,
    count_running_jobs,
    create_edit_plan,
    delete_edit_plan,
    get_ai_model,
    get_ai_recipe,
    get_edit_plan,
    get_setting,
    get_video_by_id,
    get_video_by_path,
    get_video_lineage,
    link_promoted_video,
    list_edit_plans,
    set_edit_output,
    upsert_video,
)
from auth import load_current_user, scope_required
from ask_routes import MEILI_KEY, MEILI_URL, _pick_model
from upscale_routes import resolve_choice

bp = Blueprint("edits", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
MAX_INSTRUCTION = 1000
MAX_TITLE = 120


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _view(p: dict) -> dict:
    p = dict(p)
    p.pop("user_id", None)
    p["reason"] = json.loads(p["proposal_json"]).get("reason", "") if p.get("proposal_json") else ""
    for k in ("prompt_json", "proposal_json"):     # too large for lists; the prompt only comes out in the detail
        p.pop(k, None)
    p["output_ready"] = bool(p.get("output_path")) and p.get("job_status") == "completed"
    p.pop("output_path", None)           # internal server path does not go out through the API
    p["estimated_duration"] = edits.estimate_duration(p["plan"], p.get("video_duration") or 0)
    return p


def _plan_with_model(provider, model_name, messages, duration, chat=None):
    """Asks for the plan; a single second attempt returning the reason for the refusal. Raises EditError.
    Returns (plan, {"messages", "response"}) exactly as they were exchanged."""
    error = ""
    for attempt in range(2):
        resp = (chat or ai.chat)(provider, model_name, messages, temperature=0.1)
        try:
            text = ai.message_text(resp)
            plan = edits.validate_plan(edits.extract_json(text), duration)
            return plan, {"messages": messages, "response": text}
        except edits.EditError as e:
            error = str(e)
            messages = messages + [{"role": "assistant", "content": ai.message_text(resp)[:2000]},
                                   {"role": "user", "content": f"Resposta recusada ({error}). Responda só o JSON válido."}]
    raise edits.EditError(error)


def _video_from(d: dict) -> dict | None:
    if d.get("video_id") not in (None, ""):
        try:
            return get_video_by_id(int(d["video_id"]))
        except (TypeError, ValueError):
            return None
    return get_video_by_path(str(d["video_path"])) if d.get("video_path") else None


def _transcript_of(video: dict) -> list:
    try:
        return rag.fetch_transcript(MEILI_URL, MEILI_KEY, video.get("play_path") or video["raw_path"])
    except Exception:
        return []


def _cut_ops(d: dict, video: dict) -> tuple[list, str | None]:
    """Operations marked by the person. Without start and end, with upscaling, the whole video applies.
    Returns (ops, reason for refusal)."""
    up = d.get("upscale")
    ops = []
    if not (up and d.get("start") is None and d.get("end") is None):
        ops.append({"op": "cut", "segments": [{"start": d.get("start"), "end": d.get("end")}]})
    if d.get("remove_silence"):
        ops.append({"op": "remove_silence"})
    if d.get("vertical"):
        ops.append({"op": "vertical", "mode": d["vertical"]})
    if d.get("burn_subtitles"):
        ops.append({"op": "burn_subtitles"})
    if up:
        if not isinstance(up, dict) or up.get("height") not in upscaling.HEIGHTS:
            return ops, "param_invalid"
        content = up.get("content") if up.get("content") in upscaling.CONTENTS else "real"
        engine = resolve_choice(str(up.get("engine") or upscaling.AUTO), content)
        if not engine:
            return ops, "engine_unavailable"
        if upscaling.source_side(video.get("width"), video.get("height"), d.get("vertical")) >= up["height"]:
            return ops, "upscale_not_needed"
        ops.append({"op": "upscale", "engine": engine, "height": up["height"], "sharpen": up.get("sharpen")})
    if d.get("output"):
        if not isinstance(d["output"], dict):
            return ops, "param_invalid"
        ops.append({**d["output"], "op": "output"})
    return ops, None


@bp.post("/api/edits/manual")
@scope_required("write")
def edits_manual():
    """Cut marked by the person in the player. The click is the approval, hence it requires a browser session."""
    if request.headers.get("Authorization"):
        return jsonify({"error": "approval_requires_session"}), 403
    me = load_current_user()
    d = _body()
    video = _video_from(d)
    if not video:
        return jsonify({"error": "video_not_found"}), 404
    if is_audio(video["raw_path"]) or is_image(video["raw_path"]):
        return jsonify({"error": "audio_not_supported" if is_audio(video["raw_path"]) else "image_not_supported"}), 400
    ops, reason = _cut_ops(d, video)
    if reason:
        return jsonify({"error": "plan_rejected", "reason": reason}), 422
    try:
        plan = edits.validate_plan({"ops": ops}, float(video.get("duration") or 0))
    except edits.EditError as e:
        return jsonify({"error": "plan_rejected", "reason": str(e)}), 422
    if d.get("burn_subtitles") and not _transcript_of(video):
        return jsonify({"error": "plan_rejected", "reason": "no_transcript"}), 422
    title = str(d.get("title") or "").strip()[:MAX_TITLE]
    saved = create_edit_plan(me["id"], video["id"], plan, origin="manual", title=title)
    return jsonify({"edit": _view(approve_edit_plan(saved["id"], me["id"]))}), 201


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

    video = _video_from(d)
    if not video:
        return jsonify({"error": "video_not_found"}), 404
    if is_audio(video["raw_path"]) or is_image(video["raw_path"]):
        return jsonify({"error": "audio_not_supported" if is_audio(video["raw_path"]) else "image_not_supported"}), 400
    duration = float(video.get("duration") or 0)
    if duration <= 0:
        return jsonify({"error": "video_duration_unknown"}), 422

    model = _pick_model(me, d.get("model_id"))
    if not model:
        return jsonify({"error": "no_model"}), 400
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}

    segs = _transcript_of(video)
    transcript, _ = skills.format_transcript(segs)
    messages = edits.planner_messages(recipes.to_prompt(recipe) if recipe else "", instruction,
                                      video["name"], duration, transcript)
    busy = full["provider_kind"] == "local" and count_running_jobs() > 0
    meter = ai_metrics.Meter("edit_plan", me["id"], model["id"], full["model"], queue_busy=busy)
    status = "error"
    try:
        plan, prompt = _plan_with_model(provider, full["model"], messages, duration, meter.wrap(ai.chat))
        status = "ok"
    except edits.EditError as e:
        return jsonify({"error": "plan_rejected", "reason": str(e)}), 422
    except Exception:
        return jsonify({"error": "model_failed"}), 502
    finally:
        meter.finish(status)
    if edits.op_of(plan, "burn_subtitles") and not segs:
        return jsonify({"error": "plan_rejected", "reason": "no_transcript"}), 422

    saved = create_edit_plan(me["id"], video["id"], plan, instruction, recipe, model["id"],
                             title=str(d.get("title") or "").strip()[:MAX_TITLE], model_name=full["model"],
                             prompt=prompt)
    return jsonify({"edit": _view(saved), "queue_busy": busy}), 201


def _ask_cuts(provider, model_name, messages, duration, segs, max_seconds, chat=None):
    """One call per block, with a second attempt. Returns (candidates, {"messages", "response"})."""
    error = ""
    for _ in range(2):
        text = ai.message_text((chat or ai.chat)(provider, model_name, messages, temperature=0.2))
        try:
            return cut_suggest.parse(text, duration, segs, max_seconds), {"messages": messages, "response": text}
        except edits.EditError as e:
            error = str(e)
            messages = messages + [{"role": "assistant", "content": text[:2000]},
                                   {"role": "user", "content": f"Resposta recusada ({error}). Responda só o JSON válido."}]
    raise edits.EditError(error)


@bp.post("/api/edits/suggest")
@scope_required("write")
def edits_suggest():
    """The model proposes several cuts; nothing is generated until the person approves each one."""
    me = load_current_user()
    d = _body()
    instruction = str(d.get("instruction") or "").strip()[:MAX_INSTRUCTION]
    if not instruction:
        return jsonify({"error": "instruction_required"}), 400
    try:
        count = min(cut_suggest.MAX_COUNT, max(1, int(d.get("count") or 3)))
        max_seconds = min(cut_suggest.MAX_SECONDS, max(cut_suggest.MIN_SECONDS, int(d.get("max_seconds") or 60)))
    except (TypeError, ValueError):
        return jsonify({"error": "param_invalid"}), 400
    video = _video_from(d)
    if not video:
        return jsonify({"error": "video_not_found"}), 404
    if is_audio(video["raw_path"]) or is_image(video["raw_path"]):
        return jsonify({"error": "audio_not_supported" if is_audio(video["raw_path"]) else "image_not_supported"}), 400
    duration = float(video.get("duration") or 0)
    if duration <= 0:
        return jsonify({"error": "video_duration_unknown"}), 422
    model = _pick_model(me, d.get("model_id"))
    if not model:
        return jsonify({"error": "no_model"}), 400
    segs = _transcript_of(video)
    blocks, truncated = cut_suggest.windows(segs, ai.ai_params()["ai_num_ctx"])
    if not blocks:
        return jsonify({"error": "plan_rejected", "reason": "no_transcript"}), 422

    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    per_block = max(1, -(-count // len(blocks)))
    groups, rejected = [], ""
    meter = ai_metrics.Meter("cut_suggest", me["id"], model["id"], full["model"],
                             queue_busy=full["provider_kind"] == "local" and count_running_jobs() > 0)
    chat = meter.wrap(ai.chat)
    for block in blocks:
        msgs = cut_suggest.messages(instruction, video["name"], duration, block, per_block, max_seconds)
        try:
            found, prompt = _ask_cuts(provider, full["model"], msgs, duration, segs, max_seconds, chat)
        except edits.EditError as e:       # a bad block does not bring the others down
            rejected = str(e)
            continue
        except Exception:
            meter.finish("error")
            return jsonify({"error": "model_failed"}), 502
        groups.append([{**c, "prompt": prompt} for c in found])

    meter.finish("ok" if groups else "error")
    chosen = cut_suggest.pick(groups, count)
    if not chosen:
        return jsonify({"error": "plan_rejected", "reason": rejected or "no_cuts"}), 422
    batch = uuid.uuid4().hex
    saved = []
    for c in reversed(chosen):       # the list shows the newest first: this way it comes out in video order
        prompt = c.pop("prompt")
        plan = edits.validate_plan({"summary": c["reason"], "ops": [
            {"op": "cut", "segments": [{"start": c["start"], "end": c["end"]}]}]}, duration)
        saved.append(create_edit_plan(me["id"], video["id"], plan, instruction, None, model["id"],
                                      title=c["title"], model_name=full["model"], prompt=prompt,
                                      proposal=c, batch_id=batch))
    return jsonify({"batch_id": batch, "edits": [_view(p) for p in reversed(saved)], "truncated": truncated}), 201


@bp.get("/api/edits")
@scope_required("read")
def edits_list():
    me = load_current_user()
    video_id = None
    if request.args.get("video_path"):
        video = get_video_by_path(request.args["video_path"])
        if not video:
            return jsonify({"edits": []})
        video_id = video["id"]
    return jsonify({"edits": [_view(p) for p in list_edit_plans(me["id"], video_id=video_id)]})


@bp.get("/api/edits/<int:pid>")
@scope_required("read")
def edits_get(pid: int):
    me = load_current_user()
    p = get_edit_plan(pid, me["id"])
    if not p:
        return jsonify({"error": "not_found"}), 404
    prompt = json.loads(p["prompt_json"]) if p.get("prompt_json") else None
    return jsonify({"edit": {**_view(p), "prompt": prompt}})


@bp.post("/api/edits/<int:pid>/approve")
@scope_required("write")
def edits_approve(pid: int):
    if request.headers.get("Authorization"):
        return jsonify({"error": "approval_requires_session"}), 403
    me = load_current_user()
    cur = get_edit_plan(pid, me["id"])
    if not cur:
        return jsonify({"error": "not_found"}), 404
    d = _body()
    if cur["batch_id"] and cur["status"] == "proposed" and d:
        # suggestion candidate: the person can adjust the excerpt and choose the format before generating
        ops, reason = _cut_ops({**d, "start": d.get("start", 0)}, get_video_by_id(cur["video_id"]))
        if reason:
            return jsonify({"error": "plan_rejected", "reason": reason}), 422
        try:
            plan = edits.validate_plan({"summary": cur["plan"].get("summary"), "ops": ops},
                                       float(cur.get("video_duration") or 0))
        except edits.EditError as e:
            return jsonify({"error": "plan_rejected", "reason": str(e)}), 422
        adjust_edit_proposal(pid, me["id"], plan)
    p = approve_edit_plan(pid, me["id"])
    if not p:
        return jsonify({"error": "already_decided"}), 409
    return jsonify({"edit": _view(p)})


def _safe_output(path: str | None) -> Path | None:
    """Only files inside VIDEOS_PATH/.edits."""
    if not path:
        return None
    root = (Path(VIDEOS_PATH) / ".edits").resolve()
    f = Path(path).resolve()
    return f if root in f.parents and f.is_file() else None


def _free_file(folder: str, name: str) -> Path:
    dest_dir = Path(VIDEOS_PATH) / "RAW" / folder
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9 _.-]", "_", unicodedata.normalize("NFKD", name)
                  .encode("ascii", "ignore").decode()).strip(" ._")[:80] or "corte"
    dest, n = dest_dir / f"{stem}.mp4", 2
    while dest.exists():
        dest, n = dest_dir / f"{stem}_{n}.mp4", n + 1
    return dest


@bp.post("/api/edits/<int:pid>/promote")
@scope_required("write")
def edits_promote(pid: int):
    """The cut becomes an original video of the archive: the file goes to RAW/<collection> and is indexed."""
    me = load_current_user()
    p = get_edit_plan(pid, me["id"])
    if not p:
        return jsonify({"error": "not_found"}), 404
    if p.get("promoted_video_id"):
        return jsonify({"error": "already_promoted"}), 409
    out = _safe_output(p.get("output_path")) if p.get("job_status") == "completed" else None
    if not out or not claim_edit_output(pid, p["output_path"]):
        return jsonify({"error": "not_ready"}), 409

    source = get_video_by_id(p["video_id"])
    name = str(_body().get("name") or p.get("title") or f"{source['name']} corte").strip()[:MAX_TITLE]
    folder = sanitize_rel_folder(key_of(source["folder"]))
    dest = None
    try:
        dest = _free_file(folder, name)
        shutil.move(str(out), str(dest))
    except OSError:
        set_edit_output(pid, p["output_path"])
        return jsonify({"error": "move_failed"}), 500

    probe = probe_video(dest) or {}
    info = probe.get("video") or {}
    lang = source.get("primary_lang") or get_setting("default_language", "pt-BR")
    video = upsert_video(raw_path=str(dest), play_path=str(dest), folder=f"RAW/{folder}" if folder else "RAW",
                         name=dest.stem, duration=probe.get("duration"), width=info.get("width"),
                         height=info.get("height"), fps=info.get("fps"), size_bytes=dest.stat().st_size,
                         primary_lang=lang, created_by=me["id"])
    link_promoted_video(pid, video["id"], source["id"])
    create_job(video_id=video["id"], created_by=me["id"], options={
        "primary_lang": lang, "extra_langs": [], "generate_subtitles": True, "generate_scenes": True,
        "timebox_interval": int(get_setting("default_timebox_interval", "10")), "resolutions": [],
    })
    try:
        out.parent.rmdir()
    except OSError:
        pass
    return jsonify({"edit": _view(get_edit_plan(pid, me["id"])),
                    "video": {"name": video["name"], "video_path": video["play_path"]}}), 201


@bp.get("/api/video/lineage")
@scope_required("read")
def video_lineage():
    video = get_video_by_path(request.args.get("video_path", ""))
    if not video:
        return jsonify({"name": None, "source": None, "derived": []})
    return jsonify({"name": video["name"], **get_video_lineage(video["id"])})


def _download_name(title: str | None, fallback: str) -> str:
    slug = re.sub(r"[^\w-]+", "_", title or "").strip("_")[:80]
    return f"{slug}.mp4" if slug else fallback


@bp.get("/api/edits/<int:pid>/download")
@scope_required("read")
def edits_download(pid: int):
    me = load_current_user()
    p = get_edit_plan(pid, me["id"])
    f = _safe_output(p.get("output_path")) if p and p.get("job_status") == "completed" else None
    if not f:
        return jsonify({"error": "not_found"}), 404
    return send_file(f, mimetype="video/mp4", as_attachment=request.args.get("download") == "1",
                     download_name=_download_name(p.get("title"), f.name), conditional=True)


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
