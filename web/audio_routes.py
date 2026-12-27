"""API de áudio: qualidade das faixas (leitura)."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from auth import login_required
from shared import audio_quality
from shared.db import get_video_by_path

bp = Blueprint("audio", __name__)


def _video(path) -> dict | None:
    path = str(path or "").strip()
    return get_video_by_path(path) if path else None


def _missing():
    return jsonify({"error": "video_not_found"}), 404


@bp.get("/api/audio/quality")
@login_required
def quality():
    video = _video(request.args.get("video_path"))
    return jsonify(audio_quality.get(video["id"])) if video else _missing()
