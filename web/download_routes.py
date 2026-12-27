# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Downloader: queues links (YouTube, Instagram, TikTok…) for the `downloader` service. Each one only sees their own."""

from flask import Blueprint, jsonify, request

from shared import conversion, downloads
from shared.db import (
    cancel_download,
    create_download,
    delete_download,
    get_download,
    get_setting,
    list_downloads,
    resolve_conversions,
    retry_download,
)
from auth import admin_required, load_current_user, scope_required

bp = Blueprint("downloads", __name__)


def _body() -> dict:
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _view(d: dict) -> dict:
    d = dict(d)
    d.pop("user_id", None)
    return d


def _not_found():
    return jsonify({"error": "not_found"}), 404


@bp.get("/api/downloads")
@scope_required("read")
def downloads_list():
    me = load_current_user()
    return jsonify({
        "downloads": [_view(d) for d in list_downloads(me["id"])],
        "qualities": downloads.QUALITIES,
        "resolutions": downloads.RESOLUTIONS,
        "default_folder": downloads.DEFAULT_FOLDER,
        "max_items": downloads.MAX_ITEMS,
        "cookies_configured": downloads.cookies_status()["configured"],
    })


@bp.post("/api/downloads")
@scope_required("write")
def downloads_create():
    me = load_current_user()
    b = _body()
    try:
        urls = downloads.clean_urls(b.get("urls") or b.get("url"))
        options = downloads.clean_options(b, get_setting("default_language", "pt-BR"),
                                          get_setting("default_timebox_interval", "10"))
        if "profile_ids" in b:      # only what was chosen; empty list = keep only the original
            options.update(conversions=resolve_conversions(b["profile_ids"], me["id"]), resolutions=[])
    except (downloads.DownloadError, conversion.ConversionError) as e:
        return jsonify({"error": str(e)}), 400
    results = [create_download(me["id"], u, options) for u in urls]
    return jsonify({"downloads": [_view(d) for d, _ in results],
                    "created": sum(1 for _, created in results if created)}), 201


@bp.get("/api/downloads/<int:did>")
@scope_required("read")
def downloads_get(did: int):
    d = get_download(did, load_current_user()["id"])
    return jsonify({"download": _view(d)}) if d else _not_found()


def _change(did: int, fn):
    me = load_current_user()
    if not get_download(did, me["id"]):
        return _not_found()
    if not fn(did, me["id"]):
        return jsonify({"error": "invalid_state"}), 409
    d = get_download(did, me["id"])
    return jsonify({"download": _view(d)} if d else {"ok": True})


@bp.post("/api/downloads/<int:did>/cancel")
@scope_required("write")
def downloads_cancel(did: int):
    return _change(did, cancel_download)


@bp.post("/api/downloads/<int:did>/retry")
@scope_required("write")
def downloads_retry(did: int):
    return _change(did, retry_download)


@bp.delete("/api/downloads/<int:did>")
@scope_required("write")
def downloads_delete(did: int):
    return _change(did, delete_download)


@bp.route("/api/downloads/cookies", methods=["GET", "PUT", "DELETE"])
@admin_required
def downloads_cookies():
    if request.method == "PUT":
        try:
            downloads.save_cookies(_body().get("cookies"))
        except downloads.DownloadError as e:
            return jsonify({"error": str(e)}), 400
    elif request.method == "DELETE":
        downloads.delete_cookies()
    return jsonify(downloads.cookies_status())
