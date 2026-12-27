# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Converter: `/convert` screen. The rules are in shared/convert.py; the worker does the converting."""

import os
import re
from pathlib import Path

from flask import Blueprint, current_app, jsonify, render_template, request, send_file

from shared import conversion, convert, derived, images, tech, webcopy
from shared.db import (
    create_conversion,
    create_job,
    delete_conversion,
    delete_convert_profile,
    get_conversion,
    get_video_by_id,
    get_video_by_path,
    list_audio_conversions,
    list_catalog_videos,
    list_conversions,
    list_convert_profiles,
    save_convert_profile,
    set_conversion_job,
    set_conversion_output,
)
from shared.media import AUDIO_MIME, IMAGE_MIME, is_audio, is_image, run_ffprobe
from auth import load_current_user, login_required, scope_required

bp = Blueprint("convert", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
SRT_PATH = os.environ.get("SRT_PATH", "/srt")
BATCH = re.compile(r"[a-z0-9]{8,32}")
PRESET_NAMES = {"web": "Web 720p", "mobile": "Celular", "fhd": "Full HD", "archive": "Arquivar", "edit": "Edição",
                "a_mp3": "MP3", "a_podcast": "Podcast", "a_aac": "AAC", "a_flac": "FLAC", "a_tv": "Transmissão",
                "i_web": "Web", "i_share": "Compartilhar", "i_jpg": "JPEG alta", "i_master": "TIFF"}
MAX_PROFILES = 30


def _body() -> dict:
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _error(code: str, status: int = 400):
    return jsonify({"error": code}), status


@bp.errorhandler(convert.ConvertError)
def _invalid(exc):
    return _error(str(exc))


def _item(path: str) -> dict | None:
    return get_video_by_path(path) if path else None


def _kind(video: dict) -> str:
    return "audio" if is_audio(video["raw_path"]) else "image" if is_image(video["raw_path"]) else "video"


def _source_path(video: dict) -> str:
    return video["raw_path"] if Path(video["raw_path"]).is_file() else (video.get("play_path") or video["raw_path"])


def _source(video: dict) -> dict:
    kind, path = _kind(video), _source_path(video)
    if kind == "image":
        try:
            return images.source_info(Path(path))
        except (OSError, images.ImageError):
            raise convert.ConvertError("source_unreadable") from None
    if kind == "audio":
        return convert.audio_source_info(path)
    src = convert.source_info(path)
    sheet = tech.get(video["id"]).get("video") or {}
    src.update(fps_mode=sheet.get("fps_mode"), fps_min=sheet.get("fps_min"), fps_max=sheet.get("fps_max"),
               fps_irregular=sheet.get("fps_irregular"))
    src.update(transcripts=convert.transcripts(VIDEOS_PATH, SRT_PATH, video), primary_lang=video.get("primary_lang"))
    return src


def _externals(tracks) -> dict[int, dict]:
    """Archive audios cited in the tracks. Citing anything else (video, nonexistent id) makes the track invalid."""
    out = {}
    for item in tracks if isinstance(tracks, list) else []:
        ref = str(item.get("src", "")) if isinstance(item, dict) else ""
        if not (ref.startswith("a") and ref[1:].isdigit()):
            continue
        audio = get_video_by_id(int(ref[1:]))
        if audio and is_audio(audio["raw_path"]) and Path(audio["raw_path"]).is_file():
            probe = run_ffprobe(Path(audio["raw_path"])) or {}
            codec = next((s.get("codec_name") for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
            if codec:
                out[int(ref[1:])] = {"path": audio["raw_path"], "codec": codec}
    return out


def _public(row: dict) -> dict:
    """No server paths. The state comes from the job step."""
    step, job = row.get("step_status"), row.get("job_status")
    if row.get("output_path") and (step == "completed" or row.get("job_id") is None):   # images do not use the queue
        state = "ready"
    elif step == "failed":
        state = "failed"
    elif job in (None, "canceled", "failed") or step in ("canceled", "skipped"):
        state = "canceled"
    elif job in ("paused", "pausing"):
        state = "paused"
    else:
        state = "running" if step == "running" else "queued"
    me = load_current_user()
    keys = ("id", "name", "preset", "spec", "tracks", "job_id", "batch", "video_name", "play_path", "size_bytes",
            "estimate_bytes", "device", "info", "created_at", "started_at", "finished_at")
    return {**{k: row.get(k) for k in keys}, "state": state, "progress": row.get("progress_pct") or 0,
            "playable": bool(row["playable"]), "error": row.get("error_message") if state == "failed" else None,
            "mine": row["user_id"] == me["id"], "can_delete": row["user_id"] == me["id"] or me["role"] == "admin"}


@bp.get("/convert")
@login_required
def convert_page():
    return render_template("convert.html")


@bp.get("/api/convert/source")
@scope_required("read")
def source():
    video = _item(request.args.get("video_path", "").strip())
    if not video:
        return _error("not_found", 404)
    src = _source(video)
    kind = src["kind"]
    outputs = [k for k in ([kind, "audio"] if kind == "video" else [kind]) if k != "audio" or src["tracks"]]
    presets = []
    for key, spec in convert.PRESETS.items():
        if spec["kind"] not in outputs:
            continue
        entry = {"key": key, "spec": spec}
        try:
            clean, tracks = convert.validate(spec, None, src)
            entry["estimate_bytes"] = convert.estimate(clean, tracks, src)
        except convert.ConvertError as exc:
            entry["error"] = str(exc)
        presets.append(entry)
    public = dict(src)
    if kind == "video":            # without the server paths
        public["transcripts"] = [{"key": k, "lang": (video.get("primary_lang") or "") if k == "main" else k}
                                 for k in sorted(src["transcripts"], key=lambda k: (k != "main", k))]
    data = {"video": {"name": video["name"], "play_path": video["play_path"]}, "kind": kind, "outputs": outputs,
            "source": public, "presets": presets, "max_items": convert.MAX_PER_REQUEST,
            "bases": {"video": convert.BASE, "audio": convert.AUDIO_BASE, "image": convert.IMAGE_BASE}}
    if kind == "video":
        # `copy`: in which containers the audio goes in without re-encoding (without technical data yet, the server checks on request)
        audios = [{"id": v["id"], "name": v["name"],
                   "copy": convert.copy_containers([t["codec"] for t in (tech.get(v["id"]).get("audio") or [])[:1]])}
                  for v in list_catalog_videos() if is_audio(v["raw_path"])]
        data.update(compat=convert.compat(src), original_tracks=convert.original_tracks(src), audios=audios,
                    max_tracks=convert.MAX_TRACKS)
    if kind == "image":
        data["formats"] = images.output_formats()
    return jsonify(data)


def _resolve(item: dict, src: dict) -> tuple[str | None, dict, list, dict]:
    """(preset, spec, tracks, cited audios) of a requested item, already validated."""
    if not isinstance(item, dict):
        raise convert.ConvertError("spec_invalid")
    preset = item.get("preset")
    if preset is not None and preset not in convert.PRESETS:
        raise convert.ConvertError("preset_invalid")
    externals = _externals(item.get("tracks")) if src["kind"] == "video" else {}
    spec, tracks = convert.validate(convert.PRESETS[preset] if preset else item.get("spec"), item.get("tracks"),
                                    src, externals)
    if spec["kind"] == "image" and spec["fmt"] not in images.output_formats():
        raise convert.ConvertError("fmt_invalid")
    return preset, spec, tracks, externals


@bp.post("/api/convert/check")
@scope_required("read")
def check():
    """What an adjustment will generate, without creating anything."""
    b = _body()
    video = _item(str(b.get("video_path", "")))
    if not video:
        return _error("not_found", 404)
    src = _source(video)
    _, spec, tracks, _ = _resolve(b, src)
    return jsonify({"spec": spec, "estimate_bytes": convert.estimate(spec, tracks, src),
                    "playable": convert.playable(spec, src), "upscale": convert.upscales(spec, src),
                    "copy_video": spec.get("vcodec") == "orig"})


@bp.post("/api/convert/plan")
@scope_required("read")
def plan():
    """Batch: what each output generates for each file, and what is left out and why. Creates nothing."""
    b = _body()
    paths, items = b.get("video_paths"), b.get("items") or []
    if not isinstance(paths, list) or not 1 <= len(paths) <= convert.MAX_BATCH:
        return _error("batch_size")
    if not isinstance(items, list) or len(items) > convert.MAX_PER_REQUEST:
        return _error("items_invalid")
    videos = [v for v in (_item(str(p)) for p in dict.fromkeys(map(str, paths))) if v]
    if not videos:
        return _error("not_found", 404)
    # the shape is checked once; an error here is the request's, not a file's
    totals = []
    for item in items:
        preset = item.get("preset") if isinstance(item, dict) else None
        raw = convert.PRESETS.get(preset) if preset else item.get("spec") if isinstance(item, dict) else None
        totals.append({"spec": convert.clean_spec(raw), "fits": 0, "estimate_bytes": 0, "errors": {}})
    out = []
    for video in videos:
        entry = {"video_path": video["play_path"], "name": video["name"], "kind": _kind(video), "errors": []}
        src, broken = None, None
        if items:
            try:
                src = _source(video)
            except convert.ConvertError as exc:
                broken = str(exc)
        for item, total in zip(items, totals):
            error = broken
            if src:
                try:
                    _, spec, tracks, _ = _resolve({**item, "tracks": None}, src)
                    total["fits"] += 1
                    total["estimate_bytes"] += convert.estimate(spec, tracks, src)
                except convert.ConvertError as exc:
                    error = str(exc)
            if error:
                total["errors"][error] = total["errors"].get(error, 0) + 1
            entry["errors"].append(error)
        out.append(entry)
    return jsonify({"videos": out, "items": totals, "max": convert.MAX_BATCH})


@bp.post("/api/convert")
@scope_required("write")
def create():
    b = _body()
    video = _item(str(b.get("video_path", "")))
    if not video:
        return _error("not_found", 404)
    items = b.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= convert.MAX_PER_REQUEST:
        return _error("items_invalid")
    batch = str(b.get("batch") or "")
    if batch and not BATCH.fullmatch(batch):
        return _error("batch_invalid")
    src = _source(video)
    # validates everything before writing anything
    plans = []
    for item in items:
        preset, spec, tracks, _ = _resolve(item, src)
        name = conversion.clean_name(item["name"]) if item.get("name") else ""
        plans.append((name, preset, spec, tracks))
    user = load_current_user()
    ids = [create_conversion(video["id"], user["id"], name, preset, spec, tracks, convert.playable(spec, src),
                             convert.estimate(spec, tracks, src), batch) for name, preset, spec, tracks in plans]
    if src["kind"] == "image":            # takes less than a second: does not wait behind the queue
        return _convert_images(video, ids, [spec for _, _, spec, _ in plans])
    names = [name or PRESET_NAMES.get(preset, "Personalizado") for name, preset, _, _ in plans]
    job = create_job(video_id=video["id"], created_by=user["id"],
                     options={"conversion_ids": ids, "conversion_names": names})
    set_conversion_job(ids, job["id"])
    return jsonify({"job_id": job["id"], "ids": ids}), 201


@bp.post("/api/video/web-copy")
@scope_required("write")
def web_copy():
    """Asks for the web copy again (the worker already creates it on its own; this serves those who deleted it or if it failed)."""
    video = _item(str(_body().get("video_path", "")))
    if not video:
        return _error("not_found", 404)
    if _kind(video) != "video" or not Path(video["raw_path"]).is_file():
        return _error("kind_invalid")
    cid, job_id = webcopy.queue(video, load_current_user()["id"])
    return jsonify({"id": cid, "job_id": job_id}), 201 if job_id else 200


def _convert_images(video: dict, ids: list[int], specs: list[dict]):
    """Generates all or none: if one fails, what already came out is undone."""
    source_path, made = _source_path(video), []
    try:
        for cid, spec in zip(ids, specs):
            out = convert.output_path(VIDEOS_PATH, video["id"], source_path, cid, convert.extension(spec))
            out.parent.mkdir(parents=True, exist_ok=True)
            made.append(out)
            images.convert(source_path, str(out), spec)
            set_conversion_output(cid, str(out), out.stat().st_size, "")
    except Exception:
        current_app.logger.exception("conversão de imagem falhou: %s", source_path)
        for path in made:
            path.unlink(missing_ok=True)
        for cid in ids:
            delete_conversion(cid)
        return _error("image_failed", 422)
    return jsonify({"job_id": None, "ids": ids}), 201


@bp.errorhandler(conversion.ConversionError)
def _invalid_name(exc):
    return _error(str(exc))


@bp.get("/api/convert")
@scope_required("read")
def listing():
    """With `video_path`, everything already generated from that item; without it, what the person requested."""
    path, batch = request.args.get("video_path", "").strip(), request.args.get("batch", "").strip()
    if batch:
        rows = list_conversions(user_id=load_current_user()["id"], batch=batch, limit=convert.MAX_BATCH * convert.MAX_PER_REQUEST)
    elif path:
        video = _item(path)
        if not video:
            return jsonify({"conversions": []})
        rows = list_conversions(video_id=video["id"])
    else:
        rows = list_conversions(user_id=load_current_user()["id"], limit=200)
    return jsonify({"conversions": [_public(r) for r in rows]})


@bp.get("/api/convert/extracted")
@scope_required("read")
def extracted():
    """Audios taken from videos, one item per content (video, track and excerpt) with the formats inside.
    With `video_path`, only those of that video; `q` filters by video name; `sort` = name|-name|-created|created."""
    path, only = request.args.get("video_path", "").strip(), None
    if path:
        video = _item(path)
        if not video:
            return jsonify({"items": []})
        only = video["id"]
    q = request.args.get("q", "").strip().casefold()
    groups, sheets, made = {}, {}, {}
    for row in list_audio_conversions(only):
        spec, state = row["spec"], _public(row)
        if state["state"] != "ready" or _kind(row) != "video" or q not in row["video_name"].casefold():
            continue
        key = (row["video_id"], spec.get("track") or 1, spec.get("start"), spec.get("end"))
        if key not in groups:
            tracks = sheets.setdefault(row["video_id"], tech.get(row["video_id"]).get("audio") or [])
            n = key[1]
            if row["video_id"] not in made:
                made[row["video_id"]] = derived.items_of(row["video_id"])
            item = made[row["video_id"]].get(derived.key_of_spec(spec))
            page = get_video_by_id(item) if item else None
            groups[key] = {"video_path": row["play_path"], "video_name": row["video_name"], "track": n,
                           "tracks": len(tracks), "language": tracks[n - 1]["language"] if n <= len(tracks) else None,
                           "start": key[2], "end": key[3], "created_at": row["created_at"], "files": [],
                           "item_path": page["play_path"] if page else None}
        groups[key]["files"].append({k: state[k] for k in ("id", "spec", "size_bytes", "playable", "can_delete", "created_at")})
    items = list(groups.values())                      # already comes from newest to oldest
    sort = request.args.get("sort", "name")
    if sort.lstrip("-") == "name":
        items.sort(key=lambda g: (g["video_name"].casefold(), g["track"], g["start"] or 0), reverse=sort == "-name")
    elif sort == "created":
        items.reverse()
    return jsonify({"items": items})


@bp.get("/api/convert/<int:cid>/file")
@scope_required("read")
def file(cid: int):
    row = get_conversion(cid)
    base = (Path(VIDEOS_PATH) / ".converted").resolve()
    path = Path(row["output_path"]).resolve() if row and row["output_path"] else None
    if not path or base not in path.parents or not path.is_file():
        return _error("not_found", 404)
    mime = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
            ".tiff": "image/tiff", ".avif": "image/avif", **AUDIO_MIME, **IMAGE_MIME}
    ext = path.suffix.lower()
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", row["video_name"])[:120]
    return send_file(str(path), mimetype=mime.get(ext, "application/octet-stream"), conditional=True,
                     as_attachment=request.args.get("download") == "1", download_name=f"{stem}_{cid}{ext}")


@bp.delete("/api/convert/<int:cid>")
@scope_required("write")
def remove(cid: int):
    row, me = get_conversion(cid), load_current_user()
    if not row or (row["user_id"] != me["id"] and me["role"] != "admin"):
        return _error("not_found", 404)
    if row["step_status"] == "running" and row["job_status"] in ("running", "canceling"):
        return _error("conversion_running", 409)
    if row["output_path"]:
        path = Path(row["output_path"]).resolve()
        if (Path(VIDEOS_PATH) / ".converted").resolve() in path.parents:
            path.unlink(missing_ok=True)
    delete_conversion(cid)
    return jsonify({"ok": True})


# ── The person's profiles ───────────────────────────────────────────────────

@bp.get("/api/convert/profiles")
@scope_required("read")
def profiles():
    return jsonify({"profiles": list_convert_profiles(load_current_user()["id"])})


def _save(profile_id: int | None):
    b, me = _body(), load_current_user()
    name, spec = conversion.clean_name(b.get("name")), convert.profile_spec(b.get("spec"))
    if profile_id is None and len(list_convert_profiles(me["id"])) >= MAX_PROFILES:
        return _error("too_many_profiles")
    profile = save_convert_profile(me["id"], name, spec, profile_id)
    if not profile:
        return _error("not_found", 404)
    return jsonify({"profile": profile}), 201 if profile_id is None else 200


@bp.post("/api/convert/profiles")
@scope_required("write")
def profile_create():
    return _save(None)


@bp.patch("/api/convert/profiles/<int:pid>")
@scope_required("write")
def profile_update(pid: int):
    return _save(pid)


@bp.delete("/api/convert/profiles/<int:pid>")
@scope_required("write")
def profile_delete(pid: int):
    if not delete_convert_profile(pid, load_current_user()["id"]):
        return _error("not_found", 404)
    return jsonify({"ok": True})
