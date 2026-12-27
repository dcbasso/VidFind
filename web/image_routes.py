# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Página de uma imagem do acervo: ficha, metadados da foto e direitos."""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request

from auth import login_required
from shared import audio_meta, images
from shared.db import get_video_by_path
from shared.media import is_image

bp = Blueprint("images", __name__)


@bp.get("/image")
def page():
    return render_template("image.html")


@bp.before_app_request
def _image_page():
    """Todo link para um item abre /video; se for imagem, leva à página dela."""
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
        data = images.info(Path(video["raw_path"]))      # caminho do catálogo, nunca o que veio na URL
    except (OSError, images.ImageError):
        return jsonify({"error": "image_invalid"}), 422
    return jsonify({"name": video["name"], "folder": video["folder"], "created_at": video["created_at"],
                    "path": video["play_path"], "image": data, "rights": audio_meta.rights(video["id"])})
