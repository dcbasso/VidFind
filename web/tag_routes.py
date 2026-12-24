"""API de tags. Ler: qualquer usuário. Marcar/desmarcar: escopo write. Apagar a tag: admin."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from auth import admin_required, load_current_user, login_required, scope_required
from shared import tags
from shared.db import get_video_by_path

bp = Blueprint("tags", __name__)


@bp.errorhandler(tags.TagError)
def _error(e):
    return jsonify({"error": e.code}), e.status


def _video(path: str | None) -> dict:
    video = get_video_by_path(str(path or "").strip()) if path else None
    if not video:
        raise tags.TagError("video_not_found", 404)
    return video


def _of(video: dict):
    return jsonify({"tags": tags.of_video(video["id"])})


@bp.get("/api/tags")
@login_required
def list_all():
    return jsonify({"tags": tags.list_tags()})


@bp.delete("/api/tags/<int:tag_id>")
@admin_required
def delete(tag_id: int):
    tags.delete(tag_id)
    return jsonify({"deleted": True})


@bp.get("/api/video/tags")
@login_required
def video_tags():
    return _of(_video(request.args.get("video_path")))


@bp.post("/api/video/tags")
@scope_required("write")
def video_tag_add():
    body = request.get_json(silent=True) or {}
    video = _video(body.get("video_path"))
    tags.attach(video["id"], body.get("name"), load_current_user()["id"])
    return _of(video)


@bp.delete("/api/video/tags")
@scope_required("write")
def video_tag_remove():
    video = _video(request.args.get("video_path"))
    tags.detach(video["id"], request.args.get("tag_id", type=int))
    return _of(video)
