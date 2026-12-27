"""API de comentários e revisão. Ler: qualquer usuário. Escrever: escopo write."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from auth import load_current_user, login_required, scope_required
from shared import review
from shared.db import get_video_by_path

bp = Blueprint("comments", __name__)


@bp.errorhandler(review.ReviewError)
def _error(e):
    return jsonify({"error": e.code}), e.status


def _video(path) -> dict:
    video = get_video_by_path(str(path or "").strip()) if path else None
    if not video:
        raise review.ReviewError("video_not_found", 404)
    return video


def _of(video_id: int, code: int = 200):
    return jsonify(review.thread(video_id, load_current_user())), code


@bp.get("/api/video/comments")
@login_required
def comments():
    return _of(_video(request.args.get("video_path"))["id"])


@bp.post("/api/video/comments")
@scope_required("write")
def comment_add():
    body = request.get_json(silent=True) or {}
    video = _video(body.get("video_path"))
    parent = body.get("parent_id")
    if parent is not None and not isinstance(parent, int):
        raise review.ReviewError("not_found", 404)
    review.add(video["id"], load_current_user()["id"], body.get("body"), body.get("time"), parent)
    return _of(video["id"], 201)


@bp.patch("/api/video/comments/<int:comment_id>")
@scope_required("write")
def comment_resolve(comment_id: int):
    resolved = (request.get_json(silent=True) or {}).get("resolved")
    if not isinstance(resolved, bool):
        raise review.ReviewError("invalid_resolved")
    return _of(review.resolve(comment_id, load_current_user()["id"], resolved))


@bp.delete("/api/video/comments/<int:comment_id>")
@scope_required("write")
def comment_delete(comment_id: int):
    return _of(review.delete(comment_id, load_current_user()))


@bp.put("/api/video/review")
@scope_required("write")
def review_status():
    body = request.get_json(silent=True) or {}
    video = _video(body.get("video_path"))
    review.set_status(video["id"], str(body.get("status") or ""), load_current_user()["id"])
    return _of(video["id"])
