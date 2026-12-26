"""Vídeos: ficha técnica (leitura), miniaturas e mudança de coleção (escopo write)."""

import os
import time

import requests
from flask import Blueprint, current_app, jsonify, request, send_file

from auth import login_required, scope_required
from shared import collections_registry as collections
from shared import tech, thumbs, video_move
from shared.db import get_video_by_path

bp = Blueprint("video_organize", __name__)

MEILI_URL = os.environ.get("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY = os.environ.get("MEILI_KEY", "changeme123")
INDEXES = ("videos", "video_scenes")
MAX_MOVE = 200


def _video(path) -> dict | None:
    path = str(path or "").strip()
    return get_video_by_path(path) if path else None


def _missing():
    return jsonify({"error": "video_not_found"}), 404


def _meili(method: str, path: str, **kw):
    r = requests.request(method, f"{MEILI_URL}{path}", headers={"Authorization": f"Bearer {MEILI_KEY}"}, timeout=15, **kw)
    if r.status_code != 404:            # índice ainda não criado
        r.raise_for_status()
    return r.status_code, (r.json() if r.content else {})


def _reindex(paths: list[str], folder: str) -> None:
    quoted = ", ".join('"%s"' % p.replace("\\", "\\\\").replace('"', '\\"') for p in paths)
    tasks = []
    for index in INDEXES:
        offset = 0
        while True:
            status, body = _meili("POST", f"/indexes/{index}/documents/fetch",
                                  json={"filter": f"video_path IN [{quoted}]", "fields": ["id"], "limit": 1000, "offset": offset})
            docs = [] if status == 404 else body.get("results", [])
            if not docs:
                break
            tasks.append(_meili("PUT", f"/indexes/{index}/documents",
                                json=[{"id": d["id"], "folder": folder} for d in docs])[1]["taskUid"])
            offset += len(docs)
    deadline = time.monotonic() + 30
    for uid in tasks:
        while True:
            state = _meili("GET", f"/tasks/{uid}")[1].get("status")
            if state == "succeeded":
                break
            if state in ("failed", "canceled") or time.monotonic() > deadline:
                raise requests.RequestException(f"tarefa {uid} do índice: {state}")
            time.sleep(0.2)


@bp.post("/api/videos/move")
@scope_required("write")
def move():
    body = request.get_json(silent=True) or {}
    paths, cid = body.get("video_paths"), body.get("collection_id")
    if not isinstance(paths, list) or not 0 < len(paths) <= MAX_MOVE or type(cid) is not int:
        return jsonify({"error": "param_invalid"}), 400
    target = next((c for c in collections.list_collections() if c["id"] == cid), None)
    if not target:
        return jsonify({"error": "collection_not_found"}), 404
    videos = [_video(p) for p in dict.fromkeys(paths)]
    if not all(videos):
        return _missing()
    try:
        moved = video_move.move(videos, target["folder"], _reindex)
    except video_move.Busy:
        return jsonify({"error": "busy"}), 409
    except requests.RequestException:
        current_app.logger.exception("busca indisponível ao mudar de coleção")
        return jsonify({"error": "search_unavailable"}), 503
    return jsonify({"moved": moved, "folder": video_move.folder_for(target["folder"])})


@bp.get("/api/video/tech")
@login_required
def technical():
    video = _video(request.args.get("video_path"))
    return jsonify(tech.get(video["id"])) if video else _missing()


@bp.get("/api/video/thumbnail")
@login_required
def thumbnail():
    video = _video(request.args.get("video_path"))
    if not video:
        return _missing()
    path = thumbs.get(video)
    if not path:
        return jsonify({"error": "no_thumbnail"}), 404
    res = send_file(path, mimetype="image/jpeg", conditional=True, max_age=0)
    res.headers["X-Thumbnail"] = "custom" if path == thumbs.custom_path(video["id"]) else "auto"
    return res


@bp.post("/api/video/thumbnail")
@scope_required("write")
def thumbnail_set():
    """Imagem enviada (`file`) ou o quadro do vídeo no tempo `time` (segundos)."""
    upload = request.files.get("file")
    data = request.form if upload else (request.get_json(silent=True) or {})
    video = _video(data.get("video_path"))
    if not video:
        return _missing()
    try:
        if upload:
            thumbs.from_image(video["id"], upload.stream.read(thumbs.MAX_UPLOAD + 1))
        else:
            thumbs.from_frame(video, float(data.get("time")))
    except thumbs.ThumbError as e:
        return jsonify({"error": str(e)}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "time_invalid"}), 400
    return jsonify({"ok": True})


@bp.delete("/api/video/thumbnail")
@scope_required("write")
def thumbnail_reset():
    video = _video(request.args.get("video_path"))
    if not video:
        return _missing()
    thumbs.reset(video["id"])
    return jsonify({"ok": True})
