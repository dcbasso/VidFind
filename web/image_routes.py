# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Page of an archive image: technical data, photo metadata and rights."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request

from auth import load_current_user, login_required, scope_required
from shared import audio_meta, derived, frames, images, tech
from shared.db import get_db, get_video_by_id, get_video_by_path
from shared.media import free_name, is_audio, is_image

bp = Blueprint("images", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")


@bp.errorhandler(frames.FrameError)
def _error(e):
    return jsonify({"error": e.code}), e.status


def _video(path) -> dict:
    video = get_video_by_path(path) if path else None
    if not video:
        raise frames.FrameError("video_not_found", 404)
    if is_audio(video["raw_path"]) or is_image(video["raw_path"]):
        raise frames.FrameError("kind_invalid")
    return video


@bp.post("/api/video/frame")
@scope_required("write")
def capture():
    """Saves the frame at the requested instant as a new archive image, linked to the video."""
    d = request.get_json(silent=True) or {}
    video = _video(str(d.get("video_path") or "").strip())
    fmt = d.get("format", "png")
    if fmt not in frames.FORMATS:
        raise frames.FrameError("format_invalid")
    try:
        seconds = float(d.get("time"))
    except (TypeError, ValueError):
        raise frames.FrameError("time_invalid") from None
    if not math.isfinite(seconds) or seconds < 0:
        raise frames.FrameError("time_invalid")
    src = video["raw_path"] if Path(video["raw_path"]).is_file() else video["play_path"]
    if not Path(src).is_file():
        raise frames.FrameError("video_not_found", 404)
    target, folder = derived.target_dir(VIDEOS_PATH, video)
    ms = round(seconds * 1000) % 1000
    label = f"quadro {derived.clock(seconds)}{ms:03d}"
    with tempfile.TemporaryDirectory(dir=target, prefix=".frame-") as tmp:      # hidden: the scanner does not see it
        work = Path(tmp) / f"frame.{fmt}"
        frames.grab(src, str(work), seconds, fmt)
        try:
            still = images.probe(work)
        except images.ImageError:
            raise frames.FrameError("frame_failed", 422) from None
        dest = free_name(target, derived.filename(video["name"], label, f".{fmt}"))
        shutil.move(str(work), str(dest))
    size = tech.describe(still)["video"] or {}
    made = derived.add(video, dest, folder, "frame", start=seconds, width=size.get("width"),
                       height=size.get("height"), created_by=load_current_user()["id"])
    images.register(made["id"], dest, still)
    return jsonify({"image": {"name": made["name"], "video_path": made["play_path"], "time": seconds}}), 201


@bp.get("/api/video/frames")
@login_required
def captured():
    """Frames already captured from this video, in the order they appear in it."""
    video = _video(request.args.get("video_path", "").strip())
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT v.name, v.play_path, v.width, v.height, v.size_bytes, d.start_s FROM videos v "
            "JOIN derived_items d ON d.video_id = v.id WHERE d.kind = 'frame' AND v.source_video_id = ? "
            "ORDER BY d.start_s, v.id", (video["id"],)).fetchall()
    finally:
        conn.close()
    return jsonify({"frames": [{"name": r["name"], "video_path": r["play_path"], "time": r["start_s"],
                                "width": r["width"], "height": r["height"], "size": r["size_bytes"]} for r in rows]})


@bp.get("/image")
def page():
    return render_template("image.html")


@bp.before_app_request
def _image_page():
    """Every link to an item opens /video; if it is an image, takes you to its page."""
    if request.path == "/video" and is_image(request.args.get("path")):
        return redirect("/image?" + request.query_string.decode())
    return None


@bp.get("/api/image/info")
@login_required
def info():
    path = request.args.get("video_path", "").strip()
    video = get_video_by_path(path) if path else None
    if not video or not is_image(video["raw_path"]):
        return jsonify({"error": "video_not_found"}), 404
    try:
        data = images.info(Path(video["raw_path"]))      # catalog path, never what came in the URL
    except (OSError, images.ImageError):
        return jsonify({"error": "image_invalid"}), 422
    item, source = derived.info(video["id"]), video.get("source_video_id") and get_video_by_id(video["source_video_id"])
    return jsonify({"source": source and {"name": source["name"], "video_path": source["play_path"],
                                          "time": item["start_s"] if item else None},
                    "name": video["name"], "folder": video["folder"], "created_at": video["created_at"],
                    "path": video["play_path"], "image": data, "rights": audio_meta.rights(video["id"])})
