"""Video deletion: preview of what goes along and the deletion itself.

Browser session only (it cannot be undone) and only for the admin or whoever uploaded the video.
"""

import os

import requests
from flask import Blueprint, current_app, jsonify, request

from auth import load_current_user, login_required, scope_required
from shared import thumbs, video_delete
from shared.db import get_video_by_path

bp = Blueprint("video_delete", __name__)

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
SRT_PATH = os.environ.get("SRT_PATH", "/srt")
MEILI_URL = os.environ.get("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY = os.environ.get("MEILI_KEY", "changeme123")
INDEXES = ("videos", "video_scenes")


def _clear_index(paths: list[str]) -> None:
    quoted = ", ".join('"%s"' % p.replace("\\", "\\\\").replace('"', '\\"') for p in paths)
    if not quoted:
        return
    for index in INDEXES:
        r = requests.post(f"{MEILI_URL}/indexes/{index}/documents/delete",
                          headers={"Authorization": f"Bearer {MEILI_KEY}"},
                          json={"filter": f"video_path IN [{quoted}]"}, timeout=10)
        if r.status_code != 404:            # index not created yet: there is nothing to delete
            r.raise_for_status()


def _target():
    """(video, None) or (None, error response)."""
    me = load_current_user()
    path = request.args.get("video_path", "").strip()
    video = get_video_by_path(path) if path else None
    if not video:
        return None, (jsonify({"error": "not_found"}), 404)
    if me.get("auth_type") != "session":
        return None, (jsonify({"error": "session_required"}), 403)
    if me["role"] != "admin" and video["created_by"] != me["id"]:
        return None, (jsonify({"error": "forbidden"}), 403)
    return video, None


@bp.get("/api/video/delete-preview")
@login_required
def delete_preview():
    video, error = _target()
    if error:
        return error
    me = load_current_user()
    plan = video_delete.preview(video, VIDEOS_PATH, SRT_PATH)
    return jsonify({
        "name": video["name"], "busy": plan["busy"], "bytes": plan["bytes"],
        "files": len(plan["files"]), "subtitles": len(plan["subtitles"]),
        "cuts": len(plan["cuts"]), "other_users_cuts": sum(c["user_id"] != me["id"] for c in plan["cuts"]),
        "derived": [d["name"] for d in plan["derived"]], "comments": plan["comments"],
    })


@bp.delete("/api/video")
@scope_required("write")
def delete_video():
    video, error = _target()
    if error:
        return error
    try:
        result = video_delete.delete(video, VIDEOS_PATH, SRT_PATH, _clear_index)
    except video_delete.Busy:
        return jsonify({"error": "busy"}), 409
    except requests.RequestException:
        current_app.logger.exception("search unavailable while deleting video %s", video["id"])
        return jsonify({"error": "search_unavailable"}), 503
    thumbs.remove(video["id"])
    if result["failed"]:
        current_app.logger.warning("video %s deleted, but files were left behind: %s", video["id"], result["failed"])
    return jsonify({"ok": True, "failed_files": len(result["failed"])})
