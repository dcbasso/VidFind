"""Audio API: track quality (read), export and new derived items (write scope)."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from flask import Blueprint, jsonify, request, send_file

from auth import load_current_user, login_required, scope_required
from shared import audio_edit, audio_meta, audio_quality, derived, speakers, tech
from shared.collections_registry import key_of
from shared.db import (create_job, get_db, get_setting, get_video_by_id, get_video_by_path, list_conversions,
                       upsert_video)
from shared.media import free_name, is_audio, is_image, probe_video, sanitize_filename, sanitize_rel_folder

bp = Blueprint("audio", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
MAX_NAME = 120
_LANG = re.compile(r"^[a-z]{3}$")


@bp.errorhandler(audio_meta.MetaError)
@bp.errorhandler(audio_edit.AudioError)
def _error(e):
    return jsonify({"error": e.code}), e.status


def _video(path) -> dict:
    path = str(path or "").strip()
    video = get_video_by_path(path) if path else None
    if not video:
        raise audio_edit.AudioError("video_not_found", 404)
    return video


def _tracks(video: dict) -> list[dict]:
    """Audio tracks from the technical data; without it yet, reads the file on the spot."""
    info = tech.get(video["id"])
    if info.get("status") == "ok":
        return info["audio"]
    probe = tech.run_ffprobe(Path(audio_edit.source_of(video)))
    return tech.describe(probe)["audio"] if probe else []


def _track(video: dict, value) -> int:
    try:
        track = int(value or 1)
    except (TypeError, ValueError):
        raise audio_edit.AudioError("track_invalid") from None
    if not 1 <= track <= len(_tracks(video)):
        raise audio_edit.AudioError("track_invalid")
    return track


def _adjust(video: dict, values) -> dict:
    duration = video.get("duration") or (probe_video(Path(audio_edit.source_of(video))) or {}).get("duration") or 0
    return audio_edit.adjustments(values, float(duration))


def _rate(video: dict, track: int) -> int:
    return _tracks(video)[track - 1].get("sample_rate") or 48000


def _register(source: dict, filename: str, make) -> dict:
    """Generates the file with `make(destination)` and registers it as a new archive item, in the same collection."""
    folder = sanitize_rel_folder(key_of(source["folder"]))
    target = Path(VIDEOS_PATH) / "RAW" / folder
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target, prefix=".audio-") as tmp:      # hidden: the scanner does not see it
        work = Path(tmp) / f"out{Path(filename).suffix}"
        make(str(work))
        dest = free_name(target, filename)
        shutil.move(str(work), str(dest))
    probe = probe_video(dest) or {}
    info = probe.get("video") or {}
    me = load_current_user()
    lang = source.get("primary_lang") or get_setting("default_language", "pt-BR")
    video = upsert_video(raw_path=str(dest), play_path=str(dest), folder=f"RAW/{folder}" if folder else "RAW",
                         name=dest.stem, duration=probe.get("duration"), width=info.get("width"),
                         height=info.get("height"), fps=info.get("fps"), size_bytes=dest.stat().st_size,
                         primary_lang=lang, created_by=me["id"])
    conn = get_db()
    try:
        conn.execute("UPDATE videos SET source_video_id = ? WHERE id = ?", (source["id"], video["id"]))
    finally:
        conn.close()
    create_job(video_id=video["id"], created_by=me["id"], options={
        "primary_lang": lang, "extra_langs": [], "generate_subtitles": True, "generate_scenes": not is_audio(str(dest)),
        "timebox_interval": int(get_setting("default_timebox_interval", "10")), "resolutions": [],
    })
    return {"name": video["name"], "video_path": video["play_path"]}


def _filename(name, fallback: str, suffix: str) -> str:
    name = str(name or "").strip()[:MAX_NAME] or fallback
    safe = sanitize_filename(name + suffix)
    return safe if safe.endswith(suffix) else safe + suffix


@bp.get("/api/audio/quality")
@login_required
def quality():
    return jsonify(audio_quality.get(_video(request.args.get("video_path"))["id"]))


@bp.get("/api/audio/item")
@login_required
def item():
    """What an audio page shows on the side: where it came from and its files in each format."""
    video = _video(request.args.get("video_path"))
    if not is_audio(video["raw_path"]):
        raise audio_edit.AudioError("kind_invalid")
    extracted = derived.info(video["id"])
    source = video.get("source_video_id") and get_video_by_id(video["source_video_id"])
    me = load_current_user()
    rows = derived.conversions_of(video["id"]) + list_conversions(video_id=video["id"])
    files = [{"id": r["id"], "fmt": r["spec"]["fmt"], "abr": r["spec"].get("abr"), "size_bytes": r["size_bytes"],
              "url": f"/api/convert/{r['id']}/file?download=1",
              "can_delete": r["user_id"] == me["id"] or me["role"] == "admin"}
             for r in rows if r.get("output_path") and r.get("step_status") == "completed"
             and r["spec"].get("kind") == "audio"]
    own = Path(video["raw_path"])
    fmt = own.suffix.lstrip(".").lower()
    if own.is_file() and not any(f["fmt"] == fmt for f in files):     # the item's own file
        files.insert(0, {"id": None, "fmt": fmt, "abr": None, "size_bytes": own.stat().st_size,
                         "url": "/api/video?" + urlencode({"path": video["play_path"], "download": 1}),
                         "can_delete": False})
    return jsonify({
        "extracted": extracted and {"track": extracted["track"], "start": extracted["start_s"], "end": extracted["end_s"]},
        "source": source and {"name": source["name"], "video_path": source["play_path"]},
        "files": files})


@bp.get("/api/audio/export")
@login_required
def export():
    """Downloads a track in the requested format. Nothing stays on the server."""
    video = _video(request.args.get("video_path"))
    fmt = request.args.get("format", "wav")
    if fmt not in audio_edit.FORMATS:
        raise audio_edit.AudioError("format_invalid")
    track = _track(video, request.args.get("track"))
    adjust = _adjust(video, request.args)
    suffix = audio_edit.FORMATS[fmt][0]
    fd, tmp = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    try:
        audio_edit.export(audio_edit.source_of(video), tmp, fmt, track, request.args.get("mono") == "1", adjust,
                          _rate(video, track))
        handle = open(tmp, "rb")
    finally:
        os.unlink(tmp)                  # the open file remains readable until the transfer finishes
    return send_file(handle, as_attachment=True, download_name=_filename(None, video["name"], suffix))


@bp.post("/api/audio/save")
@scope_required("write")
def save():
    """Extracts or converts a track and saves it as a new audio of the archive."""
    d = request.get_json(silent=True) or {}
    video = _video(d.get("video_path"))
    fmt = d.get("format", "wav")
    if fmt not in audio_edit.FORMATS:
        raise audio_edit.AudioError("format_invalid")
    track = _track(video, d.get("track"))
    src, adjust, rate = audio_edit.source_of(video), _adjust(video, d), _rate(video, track)
    name = _filename(d.get("name"), f"{video['name']} audio", audio_edit.FORMATS[fmt][0])
    made = _register(video, name, lambda dst: audio_edit.export(src, dst, fmt, track, d.get("mono") is True,
                                                      adjust, rate))
    return jsonify({"video": made}), 201


@bp.post("/api/audio/track")
@scope_required("write")
def set_track():
    """New video with the track of an archive audio replacing the current ones, or added to them."""
    d = request.get_json(silent=True) or {}
    video, audio = _video(d.get("video_path")), _video(d.get("audio_path"))
    mode, language = d.get("mode"), str(d.get("language") or "").strip().lower()
    if is_audio(video["raw_path"]) or is_image(video["raw_path"]) or not is_audio(audio["raw_path"]):
        raise audio_edit.AudioError("kind_invalid")
    if mode not in ("replace", "add"):
        raise audio_edit.AudioError("mode_invalid")
    if language and not _LANG.match(language):
        raise audio_edit.AudioError("language_invalid")
    src, sound = audio_edit.source_of(video), audio_edit.source_of(audio)
    existing = len(_tracks(video))
    duration = video.get("duration") or (probe_video(Path(src)) or {}).get("duration") or 0
    suffix = ".mov" if Path(src).suffix.lower() == ".mov" else ".mp4"
    name = _filename(d.get("name"), f"{video['name']} nova faixa", suffix)
    made = _register(video, name, lambda dst: audio_edit.set_track(src, sound, dst, mode, duration, existing, language))
    audio_meta.record_use(audio["id"], get_video_by_path(made["video_path"])["id"])
    return jsonify({"video": made}), 201


@bp.get("/api/audio/info")
@login_required
def info():
    """Metadata embedded in the file, role of the tracks and rights."""
    video = _video(request.args.get("video_path"))
    try:
        ixml = audio_meta.read_ixml(audio_edit.source_of(video))
    except audio_edit.AudioError:
        ixml = {}
    return jsonify({"tags": audio_meta.embedded_tags(video["id"]), "ixml": ixml,
                    "tracks": audio_meta.tracks(video["id"]), "rights": audio_meta.rights(video["id"]),
                    "roles": list(audio_meta.ROLES)})


@bp.put("/api/audio/tracks")
@scope_required("write")
def save_tracks():
    d = request.get_json(silent=True) or {}
    video = _video(d.get("video_path"))
    audio_meta.save_tracks(video["id"], d.get("tracks"))
    return jsonify({"tracks": audio_meta.tracks(video["id"])})


@bp.put("/api/video/rights")
@scope_required("write")
def save_rights():
    d = request.get_json(silent=True) or {}
    video = _video(d.get("video_path"))
    audio_meta.save_rights(video["id"], d.get("rights"), load_current_user()["id"])
    return jsonify({"rights": audio_meta.rights(video["id"])})


@bp.get("/api/audio/speakers")
@login_required
def speakers_get():
    return jsonify(speakers.get(_video(request.args.get("video_path"))["id"]))


@bp.post("/api/audio/speakers")
@scope_required("write")
def speakers_run():
    """Queues the separation of the voices."""
    d = request.get_json(silent=True) or {}
    video = _video(d.get("video_path"))
    count = d.get("count") or 0
    if type(count) is not int or not 0 <= count <= speakers.MAX_SPEAKERS:
        raise audio_edit.AudioError("count_invalid")
    if not _tracks(video):
        raise audio_edit.AudioError("no_audio")
    job = speakers.get(video["id"])["job"]
    if job and job["status"] in ("queued", "running", "paused", "canceling"):
        raise audio_edit.AudioError("busy", 409)
    made = create_job(video_id=video["id"], created_by=load_current_user()["id"],
                      options={"speakers": True, "speaker_count": count})
    return jsonify({"job_id": made["id"]}), 201


@bp.put("/api/audio/speakers/names")
@scope_required("write")
def speakers_names():
    d = request.get_json(silent=True) or {}
    video = _video(d.get("video_path"))
    try:
        found = speakers.rename(video["id"], d.get("names"))
    except ValueError:
        raise audio_edit.AudioError("param_invalid") from None
    if not found:
        raise audio_edit.AudioError("not_found", 404)
    return jsonify(speakers.get(video["id"]))
