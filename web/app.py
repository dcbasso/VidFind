# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.

import os
import sys
import hashlib
import json
import math
import time
import uuid
import shutil
from pathlib import Path

# Allow importing shared/ both in repo layout and in Docker (/app/shared)
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import requests
from flask import (
    Flask,
    render_template,
    request,
    jsonify,
    send_file,
    send_from_directory,
    Response,
    abort,
    session,
    redirect,
    url_for,
)

from shared import audio_quality, derived, images
from shared.media import AUDIO_EXTS, AUDIO_MIME, IMAGE_EXTS, IMAGE_MIME, free_name, is_image
from shared.db import (
    SUPPORTED_LANGUAGES,
    LANG_LABELS,
    init_db,
    ensure_default_admin,
    ensure_default_ai_provider,
    has_any_user,
    authenticate_user,
    create_user,
    list_users,
    update_user,
    create_api_key,
    list_api_keys,
    revoke_api_key,
    get_all_settings,
    list_video_files,
    resolve_conversions,
    get_setting,
    set_setting,
    upsert_video,
    get_video_by_id,
    get_video_by_path,
    list_catalog_videos,
    create_job,
    get_job_detail,
    list_create_activity,
    list_jobs,
    get_latest_job_for_video_path,
    control_job,
    create_upload,
    delete_upload,
    get_upload,
    mark_upload_chunk,
    complete_upload_record,
)
from shared.conversion import CODEC_LABEL, DEVICES as CONVERSION_DEVICES, ConversionError, web_safe
from shared.media import (
    available_downscales as _available_downscales,
    ensure_proxy_resolution as _ensure_proxy_resolution,
    probe_video as _probe_video,
    sanitize_filename as _sanitize_filename,
    sanitize_rel_folder as _sanitize_rel_folder,
)
from shared.media import is_audio
from auth import admin_required, can_create, can_see_queue, load_current_user, login_required, scope_required
from openapi import build_openapi_spec
from ai_routes import bp as ai_bp
from ask_routes import bp as ask_bp
from profile_routes import bp as profile_bp
from skill_routes import bp as skills_bp
from conversion_routes import bp as conversion_bp
from collection_routes import bp as collections_bp
from shared import collections_registry as collections
from recipe_routes import bp as recipes_bp
from create_routes import bp as create_bp
from create_image_routes import bp as create_images_bp
from create_book_routes import bp as create_book_bp
from edit_routes import bp as edits_bp
from download_routes import bp as downloads_bp
from delete_routes import bp as delete_bp
from tag_routes import bp as tags_bp
from video_routes import bp as video_bp
from image_routes import bp as image_bp
from audio_routes import bp as audio_bp
from convert_routes import bp as convert_bp
from upscale_routes import bp as upscaling_bp
from comment_routes import bp as comments_bp
from field_routes import bp as fields_bp
from shared import tech
from shared import library
from shared import review
from shared.messages import message

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "vidfind-dev-secret-change-me")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

MEILI_URL   = os.environ.get("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY   = os.environ.get("MEILI_KEY", "changeme123")
VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
SRT_PATH    = os.environ.get("SRT_PATH", "/srt")
INDEX_NAME   = "videos"
SCENES_INDEX = "video_scenes"

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".mxf", ".mpg", ".mpeg", ".vob", ".ts", ".m2ts", ".mts", ".avi"}
MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS | IMAGE_EXTS     # what can be uploaded and imported
DEFAULT_CHUNK_SIZE = 16 * 1024 * 1024  # 16 MB

HEADERS = {
    "Authorization": f"Bearer {MEILI_KEY}",
    "Content-Type": "application/json",
}

# Initialize SQLite schema and bootstrap admin if configured via env
init_db()
ensure_default_admin()
ensure_default_ai_provider(os.environ.get("OLLAMA_URL", ""), os.environ.get("OLLAMA_CHAT_MODEL", ""))
app.register_blueprint(ai_bp)
app.register_blueprint(collections_bp)
app.register_blueprint(ask_bp)
app.register_blueprint(profile_bp)
app.register_blueprint(skills_bp)
app.register_blueprint(recipes_bp)
app.register_blueprint(create_bp)
app.register_blueprint(create_images_bp)
app.register_blueprint(create_book_bp)
app.register_blueprint(edits_bp)
app.register_blueprint(delete_bp)
app.register_blueprint(tags_bp)
app.register_blueprint(video_bp)
app.register_blueprint(audio_bp)
app.register_blueprint(image_bp)
app.register_blueprint(upscaling_bp)
app.register_blueprint(comments_bp)
app.register_blueprint(fields_bp)
app.register_blueprint(downloads_bp)
app.register_blueprint(conversion_bp)
app.register_blueprint(convert_bp)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _meili_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _safe_resolve(base: str, user_path: str) -> Path:
    base_p = Path(base).resolve()
    full_p = Path(user_path).resolve()
    if str(full_p) != str(base_p) and not str(full_p).startswith(str(base_p) + "/"):
        abort(403)
    return full_p


def _fetch_segments(video_path: str, lang: str | None = None):
    flt = f'video_path = "{_meili_escape(video_path)}"'
    if lang:
        flt += f' AND lang = "{_meili_escape(lang)}"'
    body = {
        "q": "",
        "limit": 10000,
        "filter": flt,
        "sort": ["start:asc"],
        "attributesToRetrieve": ["start", "end", "timestamp", "text", "srt_path", "lang"],
    }
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{INDEX_NAME}/search",
            headers=HEADERS,
            json=body,
            timeout=30,
        )
        hits = r.json().get("hits", [])
        if hits or not lang:
            return hits
        # Fallback for legacy documents without lang field
        body["filter"] = f'video_path = "{_meili_escape(video_path)}"'
        r = requests.post(
            f"{MEILI_URL}/indexes/{INDEX_NAME}/search",
            headers=HEADERS,
            json=body,
            timeout=30,
        )
        return r.json().get("hits", [])
    except Exception:
        return []


def _to_srt_time(seconds):
    s = float(seconds)
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = int(s % 60)
    ms = int(round((s - int(s)) * 1000))
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def _build_srt(segments):
    parts = []
    for i, seg in enumerate(segments, 1):
        start = _to_srt_time(seg.get("start", 0))
        end   = _to_srt_time(seg.get("end", 0))
        text  = seg.get("text", "")
        parts.append(f"{i}\n{start} --> {end}\n{text}")
    return "\n\n".join(parts)


def _build_vtt(segments):
    parts = ["WEBVTT"]
    for seg in segments:
        start = _to_srt_time(seg.get("start", 0)).replace(",", ".")
        end = _to_srt_time(seg.get("end", 0)).replace(",", ".")
        # "<", "&" and a blank line have meaning in VTT: spoken text cannot turn into markup
        text = " ".join(str(seg.get("text", "")).split()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        parts.append(f"{start} --> {end}\n{text}")
    return "\n\n".join(parts) + "\n"


def _stream_file(filepath, mime):
    """Stream file with byte-range support for video seeking."""
    file_size = filepath.stat().st_size
    range_header = request.headers.get("Range")

    if range_header:
        byte_range = range_header.replace("bytes=", "").split("-")
        start = int(byte_range[0]) if byte_range[0] else 0
        end   = int(byte_range[1]) if len(byte_range) > 1 and byte_range[1] else file_size - 1
        end   = min(end, file_size - 1)
        length = end - start + 1

        def generate():
            with open(filepath, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(8192, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return Response(
            generate(),
            status=206,
            mimetype=mime,
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(length),
            },
        )

    resp = send_file(str(filepath), mimetype=mime, conditional=True)
    resp.headers["Accept-Ranges"] = "bytes"
    return resp


# ── Public routes (assets, branding config, health, login) ───────────────────

@app.route("/assets/<path:filename>")
def serve_assets(filename):
    return send_from_directory(os.path.join(app.root_path, "assets"), filename)


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "version": "3.0.0"})


@app.route("/api/config")
def app_config():
    config_path = Path(__file__).parent / "config.json"
    try:
        with open(config_path) as f:
            cfg = json.load(f)
    except Exception:
        cfg = {"logo_url": None, "title": "VidFind", "theme": "grafite"}
    cfg["languages"] = [{"id": l, "label": LANG_LABELS[l]} for l in SUPPORTED_LANGUAGES]
    return jsonify(cfg)


@app.route("/login")
def login_page():
    if load_current_user():
        return redirect(url_for("index"))
    return render_template("login.html")


@app.route("/api/auth/status")
def auth_status():
    user = load_current_user()
    return jsonify({
        "authenticated": bool(user),
        "needs_setup": not has_any_user(),
        "user": user,
    })


@app.route("/api/auth/setup", methods=["POST"])
def auth_setup():
    """First-run initial admin creation (only allowed when zero users exist)."""
    if has_any_user():
        return jsonify({"error": "already_initialized"}), 400
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    name = (data.get("name") or "Administrador").strip()
    password = data.get("password") or ""
    if not email or "@" not in email or len(password) < 6:
        return jsonify({"error": "invalid_input", "detail": message("setup_invalid")}), 400
    user = create_user(email=email, name=name, password=password, role="admin")
    session["user_id"] = user["id"]
    return jsonify({"user": user}), 201


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""
    user = authenticate_user(email, password)
    if not user:
        return jsonify({"error": "invalid_credentials"}), 401
    session["user_id"] = user["id"]
    return jsonify({"user": user})


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/auth/me")
@login_required
def auth_me():
    me = load_current_user()
    # the menu uses this to show only what the person can open
    return jsonify({"user": {**me, "access": {"queue": can_see_queue(me), "create": can_create(me)}}})


@app.route("/api/openapi.json")
@login_required
def openapi_spec():
    return jsonify(build_openapi_spec(request.host_url.rstrip("/")))


# ── Authenticated UI pages ───────────────────────────────────────────────────

@app.route("/")
@login_required
def index():
    return render_template("index.html")


@app.route("/video")
@login_required
def video_page():
    return render_template("video.html")


@app.route("/upload")
@login_required
def upload_page():
    return render_template("upload.html")


@app.route("/admin")
@app.route("/queue")
@login_required
def admin_page():
    return render_template("admin.html")


# ── Users & API Keys & Settings ──────────────────────────────────────────────

@app.route("/api/users", methods=["GET", "POST"])
@admin_required
def users_collection():
    if request.method == "GET":
        return jsonify({"users": list_users()})
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    name = (data.get("name") or "").strip() or email.split("@")[0]
    password = data.get("password") or ""
    role = data.get("role", "editor")
    if not email or "@" not in email or len(password) < 6 or role not in ("admin", "editor"):
        return jsonify({"error": "invalid_input"}), 400
    try:
        user = create_user(email=email, name=name, password=password, role=role)
    except Exception as e:
        return jsonify({"error": "email_exists", "detail": str(e)}), 409
    return jsonify({"user": user}), 201


@app.route("/api/users/<int:user_id>", methods=["PATCH"])
@admin_required
def users_update(user_id: int):
    data = request.get_json(silent=True) or {}
    me = load_current_user()
    if user_id == me["id"] and data.get("active") is False:
        return jsonify({"error": "cannot_deactivate_self"}), 400
    if data.get("create_access", None) not in (True, False, None):
        return jsonify({"error": "create_access_invalid"}), 400
    try:
        user = update_user(
            user_id,
            name=data.get("name"),
            role=data.get("role"),
            active=data.get("active"),
            password=data.get("password") or None,
            create_access=data.get("create_access", "keep"),
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if not user:
        abort(404)
    return jsonify({"user": user})


@app.route("/api/keys", methods=["GET", "POST"])
@login_required
def api_keys_collection():
    me = load_current_user()
    if request.method == "GET":
        uid = None if me["role"] == "admin" else me["id"]
        return jsonify({"keys": list_api_keys(user_id=uid)})
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name_required"}), 400
    requested_scopes = [s.strip() for s in str(data.get("scopes", "read")).split(",") if s.strip()]
    allowed_scopes = {"read", "write", "admin"} if me["role"] == "admin" else {"read", "write"}
    scopes = [s for s in requested_scopes if s in allowed_scopes] or ["read"]
    expires_days = data.get("expires_days")
    created = create_api_key(
        user_id=me["id"],
        name=name,
        scopes=",".join(scopes),
        expires_days=expires_days,
    )
    return jsonify({"api_key": created}), 201


@app.route("/api/keys/<int:key_id>", methods=["DELETE"])
@login_required
def api_keys_revoke(key_id: int):
    me = load_current_user()
    uid = None if me["role"] == "admin" else me["id"]
    ok = revoke_api_key(key_id, user_id=uid)
    if not ok:
        abort(404)
    return jsonify({"ok": True})


def _gpu_status() -> dict:
    """Result of the encoding test run by the worker; empty until it starts for the first time."""
    try:
        st = json.loads(get_setting("conversion_gpu", "") or "{}")
    except ValueError:
        st = {}
    return {"tested": bool(st), "available": bool(st.get("available")), "codecs": st.get("codecs") or [], "reason": st.get("reason") or ""}


@app.route("/api/settings", methods=["GET", "PATCH"])
@login_required
def settings_endpoint():
    if request.method == "GET":
        return jsonify({"settings": get_all_settings(), "conversion_gpu": _gpu_status()})
    me = load_current_user()
    if me["role"] != "admin":
        return jsonify({"error": "admin_required"}), 403
    data = request.get_json(silent=True) or {}
    if "conversion_device" in data:
        if data["conversion_device"] not in CONVERSION_DEVICES:
            return jsonify({"error": "conversion_device_invalid"}), 400
        # keeping an already saved "nvidia" is not an error: if the GPU is gone, the worker uses the CPU
        if data["conversion_device"] == "nvidia" and get_setting("conversion_device") != "nvidia" and not _gpu_status()["available"]:
            return jsonify({"error": "gpu_unavailable"}), 409
        set_setting("conversion_device", data["conversion_device"])
    if "queue_editors" in data:
        set_setting("queue_editors", "1" if data["queue_editors"] in (True, "1") else "0")
    if "conversion_force_cpu" in data:
        set_setting("conversion_force_cpu", "1" if data["conversion_force_cpu"] in (True, "1") else "0")
    if "default_timebox_interval" in data:
        val = max(2, min(10, int(data["default_timebox_interval"])))
        set_setting("default_timebox_interval", str(val))
    if "default_language" in data and data["default_language"] in SUPPORTED_LANGUAGES:
        set_setting("default_language", data["default_language"])
    if "max_concurrent_jobs" in data:
        val = max(1, min(16, int(data["max_concurrent_jobs"])))
        set_setting("max_concurrent_jobs", str(val))
    if "default_proxy_resolution" in data and data["default_proxy_resolution"] in ("720p", "1080p"):
        set_setting("default_proxy_resolution", data["default_proxy_resolution"])
    if "inbox_subdir" in data:
        clean = _sanitize_rel_folder(str(data["inbox_subdir"])) or "_inbox"
        set_setting("inbox_subdir", clean)
    return jsonify({"settings": get_all_settings()})


# ── Search & Discovery (with multi-lang support) ─────────────────────────────

SEARCH_MODES = {"hybrid": 0.5, "semantic": 1.0, "keyword": None}
EMBEDDER_NAME = "default"
try:
    SEMANTIC_MIN_SCORE = float(os.environ.get("SEMANTIC_MIN_SCORE", "0.72"))
except ValueError:
    SEMANTIC_MIN_SCORE = 0.72


SEMANTIC_MIN_QUERY_CHARS = 4


def _search_params():
    q      = request.args.get("q", "").strip()
    folder = request.args.get("folder", "").strip()
    lang   = request.args.get("lang", "").strip()
    mode   = request.args.get("mode", "hybrid").strip().lower()
    if mode not in SEARCH_MODES:
        mode = "hybrid"
    # With few letters (user still typing) there is no meaning to
    # compare: the vector part would only return noise. Prefix search only.
    reason = None
    if mode != "keyword" and len(q.replace(" ", "")) < SEMANTIC_MIN_QUERY_CHARS:
        mode, reason = "keyword", "short_query"
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
    except ValueError:
        limit = 50
    filters = []
    if folder:
        filters.append(collections.meili_filter(folder))
    if lang:
        filters.append(f'lang = "{_meili_escape(lang)}"')
    return q, " AND ".join(filters), mode, limit, reason


def _search_query(index_uid: str, field: str, q: str, flt: str, mode: str) -> dict:
    body = {
        "indexUid": index_uid,
        "q": q,
        "attributesToHighlight": [field],
        "highlightPreTag": "<mark>",
        "highlightPostTag": "</mark>",
        "showRankingScore": True,
    }
    if flt:
        body["filter"] = flt
    ratio = SEARCH_MODES[mode]
    if ratio is not None:
        body["hybrid"] = {"embedder": EMBEDDER_NAME, "semanticRatio": ratio}
        # Vector search always "finds something": the threshold avoids irrelevant noise.
        body["rankingScoreThreshold"] = SEMANTIC_MIN_SCORE
    return body


def _multi_search(queries: list[dict], federated_limit: int | None, mode: str):
    """Runs the search; if the embedder is not ready, falls back to keyword.

    Returns (result_json, mode_used).
    """
    def run(qs):
        payload = {"queries": qs}
        if federated_limit is not None:
            payload["federation"] = {"limit": federated_limit}
        return requests.post(f"{MEILI_URL}/multi-search", headers=HEADERS, json=payload, timeout=30)

    r = run(queries)
    if r.status_code == 200 or mode == "keyword":
        return r.json(), mode
    app.logger.warning("Search %s failed (%s): %s — using keyword", mode, r.status_code, r.text[:300])
    fallback = []
    for q in queries:
        q = dict(q)
        q.pop("hybrid", None)
        q.pop("rankingScoreThreshold", None)
        fallback.append(q)
    return run(fallback).json(), "keyword"


def _hit_common(h: dict) -> dict:
    return {
        "video_name": h.get("video_name"),
        "video_path": h.get("video_path"),
        "folder":     h.get("folder"),
        "lang":       h.get("lang", "pt-BR"),
        "timestamp":  h.get("timestamp"),
        "start":      h.get("start"),
        "score":      round(h.get("_rankingScore", 0) or 0, 4),
    }


def _single_index_search(index_uid: str, field: str):
    q, flt, mode, limit, reason = _search_params()
    if not q:
        return jsonify({"hits": [], "total": 0, "mode": mode})
    query = _search_query(index_uid, field, q, flt, mode)
    query["limit"] = limit
    data, used = _multi_search([query], None, mode)
    res = (data.get("results") or [{}])[0]
    hits = []
    for h in res.get("hits", []):
        item = _hit_common(h)
        item[field] = h.get("_formatted", {}).get(field, h.get(field))
        hits.append(item)
    return jsonify({"hits": hits, "total": res.get("estimatedTotalHits", len(hits)), "mode": used,
                    "mode_reason": reason or ("embedder_unavailable" if used != mode else None)})


@app.route("/api/search")
@login_required
def search():
    return _single_index_search(INDEX_NAME, "text")


@app.route("/api/search/scenes")
@login_required
def search_scenes():
    return _single_index_search(SCENES_INDEX, "description")


@app.route("/api/search/all")
@login_required
def search_all():
    """General search: speech + scenes in a single ranking (federated multi-search)."""
    q, flt, mode, limit, reason = _search_params()
    if not q:
        return jsonify({"hits": [], "total": 0, "mode": mode})
    queries = [
        _search_query(INDEX_NAME, "text", q, flt, mode),
        _search_query(SCENES_INDEX, "description", q, flt, mode),
    ]
    data, used = _multi_search(queries, limit, mode)
    hits = []
    for h in data.get("hits", []):
        is_scene = h.get("_federation", {}).get("indexUid") == SCENES_INDEX
        field = "description" if is_scene else "text"
        item = _hit_common(h)
        item["type"] = "scene" if is_scene else "caption"
        item["text"] = h.get("_formatted", {}).get(field, h.get(field))
        hits.append(item)
    return jsonify({"hits": hits, "total": data.get("estimatedTotalHits", len(hits)), "mode": used,
                    "mode_reason": reason or ("embedder_unavailable" if used != mode else None)})


@app.route("/api/folders")
@login_required
def folders():
    folders_set = set()
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{INDEX_NAME}/search",
            headers=HEADERS,
            json={"q": "", "limit": 1000, "attributesToRetrieve": ["folder"]},
            timeout=10,
        )
        for h in r.json().get("hits", []):
            if h.get("folder"):
                folders_set.add(h["folder"])
    except Exception:
        pass
    for v in list_catalog_videos():
        if v.get("folder"):
            folders_set.add(v["folder"])
    return jsonify(sorted(folders_set))


@app.route("/api/languages")
@login_required
def languages():
    """Content languages present in the archive (subtitles + scenes), with counts."""
    counts: dict[str, int] = {}
    for index_uid in (INDEX_NAME, SCENES_INDEX):
        try:
            r = requests.post(
                f"{MEILI_URL}/indexes/{index_uid}/search",
                headers=HEADERS,
                json={"q": "", "limit": 0, "facets": ["lang"]},
                timeout=10,
            )
            for code, n in (r.json().get("facetDistribution", {}).get("lang") or {}).items():
                counts[code] = counts.get(code, 0) + n
        except Exception:
            pass
    return jsonify([
        {"code": code, "label": LANG_LABELS.get(code, code), "count": n}
        for code, n in sorted(counts.items(), key=lambda kv: -kv[1])
    ])


@app.route("/api/stats")
@login_required
def stats():
    sub, vis = {}, {}
    try:
        r_sub = requests.get(f"{MEILI_URL}/indexes/{INDEX_NAME}/stats", headers=HEADERS, timeout=5)
        if r_sub.ok:
            sub = r_sub.json()
    except Exception:
        pass
    try:
        r_vis = requests.get(f"{MEILI_URL}/indexes/{SCENES_INDEX}/stats", headers=HEADERS, timeout=5)
        if r_vis.ok:
            vis = r_vis.json()
    except Exception:
        pass
    return jsonify({
        **sub,
        "sceneDocuments": vis.get("numberOfDocuments", 0),
    })


@app.route("/api/system")
@login_required
def system_info():
    """System-wide index stats for the system data dialog."""
    captions = scenes = None
    last_indexed = None
    try:
        r = requests.get(f"{MEILI_URL}/indexes/{INDEX_NAME}/stats", headers=HEADERS, timeout=5)
        if r.ok:
            captions = r.json().get("numberOfDocuments")
    except Exception:
        pass
    try:
        r = requests.get(f"{MEILI_URL}/indexes/{SCENES_INDEX}/stats", headers=HEADERS, timeout=5)
        if r.ok:
            scenes = r.json().get("numberOfDocuments")
    except Exception:
        pass

    videos_set, folders_set = set(), set()
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{INDEX_NAME}/search",
            headers=HEADERS,
            json={"q": "", "limit": 10000, "attributesToRetrieve": ["video_path", "folder"]},
            timeout=30,
        )
        for h in r.json().get("hits", []):
            if h.get("video_path"):
                videos_set.add(h["video_path"])
            if h.get("folder"):
                folders_set.add(h["folder"])
    except Exception:
        pass
    for v in list_catalog_videos():
        videos_set.add(v["play_path"])
        if v.get("folder"):
            folders_set.add(v["folder"])

    try:
        r = requests.get(f"{MEILI_URL}/indexes/{INDEX_NAME}", headers=HEADERS, timeout=5)
        if r.ok:
            last_indexed = r.json().get("updatedAt")
    except Exception:
        pass

    disk_bytes = None
    try:
        base = Path(VIDEOS_PATH)
        if base.exists():
            total = 0
            for p in base.rglob("*"):
                if p.is_file() and p.suffix.lower() in MEDIA_EXTS:
                    try:
                        total += p.stat().st_size
                    except Exception:
                        pass
            disk_bytes = total
    except Exception:
        pass

    return jsonify({
        "folders": len({collections.key_of(f) for f in folders_set} - {""}),
        "videos": len(videos_set),
        "captions": captions,
        "scenes": scenes,
        "last_indexed": last_indexed,
        "disk_bytes": disk_bytes,
    })


def _catalog_listing() -> list[dict]:
    return library.listing(MEILI_URL, HEADERS, (INDEX_NAME, SCENES_INDEX))


@app.route("/api/videos")
@login_required
def videos():
    """List all unique videos merging SQLite catalog (including processing ones) + Meilisearch."""
    return jsonify(sorted(_catalog_listing(), key=lambda x: (x.get("folder") or "", x.get("video_name") or "")))


@app.route("/api/library")
@login_required
def video_library():
    """Library with technical data: filters, sorting and pages done on the server (shared/library.py)."""
    result = library.query(library.attach_tech(_catalog_listing()), request.args)
    for item in result["items"]:
        raw = item.pop("raw_path", None)
        if raw and (is_audio(raw) or is_image(raw)):
            _card_extras(item, raw)
    return jsonify(result)


CARD_BARS = 60


def _card_extras(item: dict, raw: str) -> None:
    """For the card: which video the item came from and, for audio, the formats and the waveform."""
    row = get_video_by_path(item["video_path"])
    if not row:
        return
    origin = derived.info(row["id"])
    source = row.get("source_video_id") and get_video_by_id(row["source_video_id"])
    if source:
        item["source"] = {"video_name": source["name"], "video_path": source["play_path"],
                          "time": origin["start_s"] if origin else None}
    if not is_audio(raw):
        return
    formats = [Path(raw).suffix.lstrip(".").lower()]
    formats += [r["spec"]["fmt"] for r in derived.conversions_of(row["id"]) if r.get("output_path")]
    item["formats"] = list(dict.fromkeys(formats))
    tracks = audio_quality.get(row["id"])["tracks"]
    peaks = tracks[0]["peaks"] if tracks else []
    bars = min(CARD_BARS, len(peaks))
    item["peaks"] = [max(peaks[i * len(peaks) // bars:(i + 1) * len(peaks) // bars]) for i in range(bars)]


HOME_LIMIT = 8


@app.route("/api/home")
@login_required
def home():
    """Home screen: what to review, open comments and what arrived recently."""
    videos = library.attach_tech(_catalog_listing())

    def card(v: dict) -> dict:
        info = v.get("tech") or {}
        return {"video_path": v["video_path"], "video_name": v.get("video_name"), "folder": v.get("folder"),
                "created_at": v.get("created_at"), "duration": info.get("duration"), "status": v["status"],
                "review": v.get("review"), "open_comments": v.get("open_comments", 0)}

    # "needs changes" before "in review"; within each group, newest first
    newest = sorted(videos, key=lambda v: v.get("created_at") or "", reverse=True)
    pending = sorted((v for v in newest if v.get("review") in ("changes", "review")), key=lambda v: v["review"] != "changes")
    comments, open_total = review.open_comments(HOME_LIMIT)
    return jsonify({
        "to_review": [card(v) for v in pending[:HOME_LIMIT]], "to_review_total": len(pending),
        "comments": comments, "comments_total": open_total,
        "recent": [card(v) for v in newest if v.get("created_at")][:HOME_LIMIT],
    })


@app.route("/api/video/languages")
@login_required
def video_languages():
    """Return available subtitle and scene languages for a given video."""
    video_path = request.args.get("video_path", "").strip()
    if not video_path:
        return jsonify({"error": "video_path required"}), 400
    sub_langs, scene_langs = set(), set()
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{INDEX_NAME}/search",
            headers=HEADERS,
            json={
                "q": "",
                "limit": 1000,
                "filter": f'video_path = "{_meili_escape(video_path)}"',
                "attributesToRetrieve": ["lang"],
            },
            timeout=10,
        )
        for h in r.json().get("hits", []):
            sub_langs.add(h.get("lang") or "pt-BR")
    except Exception:
        pass
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{SCENES_INDEX}/search",
            headers=HEADERS,
            json={
                "q": "",
                "limit": 1000,
                "filter": f'video_path = "{_meili_escape(video_path)}"',
                "attributesToRetrieve": ["lang"],
            },
            timeout=10,
        )
        for h in r.json().get("hits", []):
            scene_langs.add(h.get("lang") or "pt-BR")
    except Exception:
        pass
    return jsonify({
        "subtitles": sorted(sub_langs),
        "scenes": sorted(scene_langs),
    })


def _source_segments(video_path: str, lang: str | None) -> list[dict] | None:
    """Speech of the video the audio was taken from, with times counted from the start of the excerpt.
    None = the item is not an extracted audio."""
    video = get_video_by_path(video_path)
    item = video and derived.info(video["id"])
    source = item and item["kind"] == "audio" and video.get("source_video_id") \
        and get_video_by_id(video["source_video_id"])
    if not source:
        return None
    start, end = item["start_s"] or 0, item["end_s"]
    out = []
    for seg in _fetch_segments(source["play_path"], lang=lang):
        a, b = float(seg.get("start") or 0), float(seg.get("end") or 0)
        if b <= start or (end is not None and a >= end):
            continue
        at = max(0.0, a - start)
        out.append({**seg, "start": at, "end": max(at, (min(b, end) if end is not None else b) - start),
                    "timestamp": f"{int(at) // 3600:02d}:{int(at) % 3600 // 60:02d}:{int(at) % 60:02d}"})
    return out


@app.route("/api/transcript")
@login_required
def transcript():
    video_path = request.args.get("video_path", "").strip()
    lang = request.args.get("lang", "").strip() or None
    if not video_path:
        return jsonify({"error": "video_path required"}), 400
    segments = _fetch_segments(video_path, lang=lang)
    inherited = None
    if not segments:
        inherited = _source_segments(video_path, lang)
        segments = inherited if inherited is not None else segments
    out = {"segments": segments, "total": len(segments)}
    if inherited is not None:
        out["from_source"] = True
    if not segments:
        out["no_audio"] = _video_without_audio(video_path)
    return jsonify(out)


def _video_without_audio(video_path: str) -> bool:
    """True if the file exists and has no audio track (explains the empty subtitles)."""
    try:
        p = Path(video_path).resolve()
        base = Path(VIDEOS_PATH).resolve()
        if not str(p).startswith(str(base) + "/") or not p.exists():
            return False
        probe = _probe_video(p)
        return bool(probe) and probe.get("audio") is None
    except Exception:
        return False


@app.route("/api/subtitle")
@login_required
def subtitle():
    video_path = request.args.get("video_path", "").strip()
    lang = request.args.get("lang", "").strip() or None
    if not video_path:
        abort(400)
    segments = _fetch_segments(video_path, lang=lang)
    if not segments:
        abort(404)

    if request.args.get("format") == "vtt":            # player subtitle track
        return Response(_build_vtt(segments), mimetype="text/vtt; charset=utf-8")

    video_name = Path(video_path).stem
    suffix = f".{lang}" if lang else ""

    srt_rel = segments[0].get("srt_path", "")
    if srt_rel and SRT_PATH:
        try:
            srt_file = _safe_resolve(SRT_PATH, srt_rel)
            if srt_file.exists():
                return send_file(
                    str(srt_file),
                    as_attachment=True,
                    download_name=f"{video_name}{suffix}.srt",
                    mimetype="text/plain; charset=utf-8",
                )
        except Exception:
            pass

    content = _build_srt(segments)
    return Response(
        content,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{video_name}{suffix}.srt"'},
    )


@app.route("/api/transcript/txt")
@login_required
def transcript_txt():
    video_path = request.args.get("video_path", "").strip()
    lang = request.args.get("lang", "").strip() or None
    if not video_path:
        abort(400)
    segments = _fetch_segments(video_path, lang=lang)
    if not segments:
        abort(404)

    video_name = Path(video_path).stem
    suffix = f"_{lang}" if lang else ""
    txt = "\n".join(seg.get("text", "") for seg in segments if seg.get("text", "").strip())
    return Response(
        txt,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{video_name}{suffix}.txt"'},
    )


@app.route("/api/video")
@login_required
def video():
    path = request.args.get("path", "").strip()
    if not path:
        abort(400)
    try:
        video_file = _safe_resolve(VIDEOS_PATH, path)
    except Exception:
        abort(403)
    if not video_file.exists():
        abort(404)

    ext  = video_file.suffix.lower()
    mime = AUDIO_MIME.get(ext) or IMAGE_MIME.get(ext) or ("video/mp4" if ext == ".mp4" else "video/quicktime" if ext == ".mov"
                                   else "application/octet-stream")

    as_dl = request.args.get("download") == "1"
    if as_dl:
        return send_file(str(video_file), as_attachment=True, mimetype=mime)

    return _stream_file(video_file, mime)


def _resolution_tokens():
    config_path = Path(__file__).parent / "config.json"
    try:
        with open(config_path) as f:
            toks = json.load(f).get("resolutions")
        if isinstance(toks, list) and toks:
            return [str(t) for t in toks]
    except Exception:
        pass
    return ["4k", "1080p", "720p", "RAW"]


def _resolution_label(token: str) -> str:
    return token.upper() if token.lower().endswith("k") else token


def _find_raw_variant(folder: Path, clip_id: str):
    try:
        if not folder.is_dir():
            return None
        for f in folder.iterdir():
            if f.is_file() and (f.stem.lower() == clip_id.lower() or f.stem.lower().startswith(clip_id.lower() + "_")):
                return f
    except Exception:
        pass
    return None


def _resolution_variants(video_path: str):
    try:
        base = Path(VIDEOS_PATH).resolve()
        orig = _safe_resolve(VIDEOS_PATH, video_path)
        rel = orig.relative_to(base)
    except Exception:
        return []
    parts = rel.parts
    if len(parts) < 2:
        return []
    tokens = _resolution_tokens()
    cur = parts[0]
    if cur not in tokens:
        return []
    stem, suffix = orig.stem, orig.suffix
    cur_sfx = f"_{cur}"
    base_stem = stem[: -len(cur_sfx)] if stem.endswith(cur_sfx) else stem
    clip_id = base_stem.split("_")[0]
    variants = []
    for tok in tokens:
        folder = base.joinpath(tok, *parts[1:-1])
        if tok == "RAW":
            cand = _find_raw_variant(folder, base_stem) or _find_raw_variant(folder, clip_id)
        else:
            cand = None
            for ext_try in (".mp4", suffix):
                name = f"{base_stem}_{tok}{ext_try}"
                candidate = folder / name
                if candidate.is_file():
                    cand = candidate
                    break
        if cand is None:
            continue
        try:
            variants.append({
                "token": tok,
                "label": _resolution_label(tok),
                "path": str(cand),
                "size": cand.stat().st_size,
            })
        except Exception:
            continue
    return variants


@app.route("/api/resolutions")
@login_required
def resolutions():
    video_path = request.args.get("video_path", "").strip()
    if not video_path:
        abort(400)
    # the player may be using a conversion; the mirrored folders always start from RAW
    known = get_video_by_path(video_path)
    variants = _resolution_variants(known["raw_path"] if known else video_path)
    seen = {v["path"] for v in variants}
    for f in list_video_files(known["id"]) if known else []:
        if f["path"] in seen or not Path(f["path"]).is_file():
            continue
        height = f" {f['height']}p" if f["height"] else ""
        variants.append({"token": f"file-{hashlib.sha1(f['path'].encode()).hexdigest()[:10]}",
                         "label": f"{f['label']} · {CODEC_LABEL.get(f['codec'], f['codec'])}{height}",
                         "path": f["path"], "size": f["size_bytes"], "device": f["device"], "seconds": f["seconds"]})
    return jsonify({"variants": variants})


@app.route("/api/scenes")
@login_required
def scenes_api():
    video_path = request.args.get("video_path", "").strip()
    lang = request.args.get("lang", "").strip() or None
    if not video_path:
        return jsonify({"error": "video_path required"}), 400
    flt = f'video_path = "{_meili_escape(video_path)}"'
    if lang:
        flt += f' AND lang = "{_meili_escape(lang)}"'
    body = {
        "q": "",
        "limit": 10000,
        "filter": flt,
        "sort": ["start:asc"],
        "attributesToRetrieve": ["start", "end", "timestamp", "description", "lang"],
    }
    try:
        r = requests.post(
            f"{MEILI_URL}/indexes/{SCENES_INDEX}/search",
            headers=HEADERS,
            json=body,
            timeout=30,
        )
        segments = r.json().get("hits", [])
        if not segments and lang:
            body["filter"] = f'video_path = "{_meili_escape(video_path)}"'
            r = requests.post(
                f"{MEILI_URL}/indexes/{SCENES_INDEX}/search",
                headers=HEADERS,
                json=body,
                timeout=30,
            )
            segments = r.json().get("hits", [])
    except Exception:
        segments = []
    return jsonify({"segments": segments, "total": len(segments)})


@app.route("/api/scenes/txt")
@login_required
def scenes_txt():
    video_path = request.args.get("video_path", "").strip()
    lang = request.args.get("lang", "").strip() or None
    if not video_path:
        abort(400)
    flt = f'video_path = "{_meili_escape(video_path)}"'
    if lang:
        flt += f' AND lang = "{_meili_escape(lang)}"'
    body = {
        "q": "",
        "limit": 10000,
        "filter": flt,
        "sort": ["start:asc"],
        "attributesToRetrieve": ["timestamp", "description"],
    }
    r = requests.post(
        f"{MEILI_URL}/indexes/{SCENES_INDEX}/search",
        headers=HEADERS,
        json=body,
        timeout=30,
    )
    segments = r.json().get("hits", [])
    if not segments:
        abort(404)
    video_name = Path(video_path).stem
    suffix = f"_{lang}" if lang else ""
    lines = [
        f"[{seg.get('timestamp', '')}] {seg.get('description', '')}"
        for seg in segments
        if seg.get("description", "").strip()
    ]
    return Response(
        "\n".join(lines),
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{video_name}{suffix}_cenas.txt"'},
    )


@app.route("/api/metadata")
@login_required
def metadata():
    video_path = request.args.get("video_path", "").strip()
    if not video_path:
        abort(400)
    try:
        video_file = _safe_resolve(VIDEOS_PATH, video_path)
    except Exception:
        abort(403)
    if not video_file.exists():
        abort(404)
    probe = _probe_video(video_file)
    if not probe:
        return jsonify({"error": "ffprobe_failed"}), 500
    return jsonify(probe)


# ── Chunked Resumable Uploads ────────────────────────────────────────────────

@app.route("/api/uploads/init", methods=["POST"])
@scope_required("write")
def upload_init():
    me = load_current_user()
    data = request.get_json(silent=True) or {}
    filename = _sanitize_filename(data.get("filename", ""))
    ext = Path(filename).suffix.lower()
    if ext not in MEDIA_EXTS:
        return jsonify({"error": "unsupported_format", "allowed": sorted(MEDIA_EXTS)}), 400
    total_size = int(data.get("total_size") or 0)
    if total_size <= 0:
        return jsonify({"error": "invalid_size"}), 400

    chunk_size = int(data.get("chunk_size") or DEFAULT_CHUNK_SIZE)
    chunk_size = max(256 * 1024, min(64 * 1024 * 1024, chunk_size))
    total_chunks = max(1, math.ceil(total_size / chunk_size))
    target_folder = _sanitize_rel_folder(data.get("folder", ""))

    upload_id = uuid.uuid4().hex
    tmp_dir = Path(VIDEOS_PATH) / ".uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    temp_path = str(tmp_dir / f"{upload_id}.part")
    # Pre-create empty file
    with open(temp_path, "wb"):
        pass

    rec = create_upload(
        upload_id=upload_id,
        user_id=me["id"],
        filename=filename,
        target_folder=target_folder,
        total_size=total_size,
        chunk_size=chunk_size,
        total_chunks=total_chunks,
        temp_path=temp_path,
    )
    return jsonify({"upload": rec}), 201


@app.route("/api/uploads/<upload_id>", methods=["GET"])
@scope_required("write")
def upload_status(upload_id: str):
    rec = get_upload(upload_id)
    if not rec:
        abort(404)
    return jsonify({"upload": rec})


@app.route("/api/uploads/<upload_id>", methods=["DELETE"])
@scope_required("write")
def upload_cancel(upload_id: str):
    """Upload interrupted by the person: deletes the partial file (only their own; admin can delete any)."""
    me = load_current_user()
    rec = get_upload(upload_id)
    if not rec or (rec["user_id"] != me["id"] and me.get("role") != "admin"):
        abort(404)
    if rec["status"] != "uploading":
        return jsonify({"error": "already_completed"}), 409
    Path(rec["temp_path"]).unlink(missing_ok=True)
    delete_upload(upload_id)
    return jsonify({"ok": True})


@app.route("/api/uploads/<upload_id>/chunk", methods=["PATCH", "PUT"])
@scope_required("write")
def upload_chunk(upload_id: str):
    rec = get_upload(upload_id)
    if not rec or rec["status"] != "uploading":
        abort(404)
    try:
        chunk_index = int(request.args.get("index", "-1"))
    except ValueError:
        return jsonify({"error": "invalid_chunk_index"}), 400
    if chunk_index < 0 or chunk_index >= rec["total_chunks"]:
        return jsonify({"error": "chunk_out_of_range"}), 400

    offset = chunk_index * rec["chunk_size"]
    temp_path = Path(rec["temp_path"])
    temp_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "r+b" if temp_path.exists() else "wb"
    with open(temp_path, mode) as f:
        f.seek(offset)
        while True:
            buf = request.stream.read(65536)
            if not buf:
                break
            f.write(buf)

    updated = mark_upload_chunk(upload_id, chunk_index)
    return jsonify({
        "upload_id": upload_id,
        "chunk_index": chunk_index,
        "received_count": len(updated["received_chunks"]),
        "total_chunks": updated["total_chunks"],
    })


@app.route("/api/uploads/<upload_id>/complete", methods=["POST"])
@scope_required("write")
def upload_complete(upload_id: str):
    me = load_current_user()
    rec = get_upload(upload_id)
    if not rec:
        abort(404)
    if rec["status"] == "completed" and rec.get("raw_path"):
        video = get_video_by_path(rec["raw_path"])
        probe = rec.get("probe")
        h = (probe.get("video") or {}).get("height") if probe else None
        return jsonify({
            "video": video,
            "probe": probe,
            "web_safe": web_safe(rec["raw_path"], ((probe or {}).get("video") or {}).get("codec")),
            "available_resolutions": _available_downscales(h),
        })

    if len(rec["received_chunks"]) < rec["total_chunks"]:
        return jsonify({
            "error": "incomplete_upload",
            "received": len(rec["received_chunks"]),
            "expected": rec["total_chunks"],
        }), 400

    dest_dir = Path(VIDEOS_PATH) / "RAW"
    if rec["target_folder"]:
        dest_dir = dest_dir / rec["target_folder"]
    dest_dir.mkdir(parents=True, exist_ok=True)

    dest_file = free_name(dest_dir, rec["filename"])

    shutil.move(rec["temp_path"], str(dest_file))

    still = None
    if is_image(dest_file.name):
        try:
            still = images.probe(dest_file)
        except images.ImageError as e:
            dest_file.unlink(missing_ok=True)
            return jsonify({"error": str(e)}), 400
    probe = tech.describe(still) if still else _probe_video(dest_file)
    vinfo = (probe.get("video") or {}) if probe else {}
    height = vinfo.get("height")

    folder_display = f"RAW/{rec['target_folder']}" if rec["target_folder"] else "RAW"
    video = upsert_video(
        raw_path=str(dest_file),
        play_path=str(dest_file),
        folder=folder_display,
        name=dest_file.stem,
        duration=probe.get("duration") if probe else None,
        width=vinfo.get("width"),
        height=height,
        fps=vinfo.get("fps"),
        size_bytes=dest_file.stat().st_size,
        primary_lang=get_setting("default_language", "pt-BR"),
        created_by=me["id"],
    )
    if still:
        images.register(video["id"], dest_file, still)
    complete_upload_record(upload_id, str(dest_file), probe)

    return jsonify({
        "video": video,
        "probe": probe,
        "web_safe": web_safe(str(dest_file), vinfo.get("codec")),
        "available_resolutions": _available_downscales(height),
        "default_proxy": get_setting("default_proxy_resolution", "720p"),
    })


# ── Samba Inbox Ingestion (_inbox) ───────────────────────────────────────────

@app.route("/api/inbox", methods=["GET"])
@login_required
def inbox_list():
    inbox_subdir = get_setting("inbox_subdir", "_inbox")
    inbox_root = Path(VIDEOS_PATH) / inbox_subdir
    inbox_root.mkdir(parents=True, exist_ok=True)

    now_ts = time.time()
    files = []
    for dirpath, dirnames, filenames in os.walk(inbox_root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            if p.suffix.lower() not in MEDIA_EXTS:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            rel = str(p.relative_to(inbox_root))
            age = now_ts - st.st_mtime
            files.append({
                "rel_path": rel,
                "name": fname,
                "subfolder": str(p.relative_to(inbox_root).parent).replace(".", ""),
                "size": st.st_size,
                "mtime": st.st_mtime,
                "status": "copying" if age < 5 else "ready",
            })

    return jsonify({
        "inbox_path": str(inbox_root),
        "inbox_subdir": inbox_subdir,
        "files": files,
    })


@app.route("/api/inbox/import", methods=["POST"])
@scope_required("write")
def inbox_import():
    me = load_current_user()
    data = request.get_json(silent=True) or {}
    rel_paths = data.get("files") or []
    if not isinstance(rel_paths, list) or not rel_paths:
        return jsonify({"error": "files_required"}), 400

    inbox_subdir = get_setting("inbox_subdir", "_inbox")
    inbox_root = (Path(VIDEOS_PATH) / inbox_subdir).resolve()
    target_folder = _sanitize_rel_folder(data.get("folder", ""))

    primary_lang = data.get("primary_lang") or get_setting("default_language", "pt-BR")
    if primary_lang not in SUPPORTED_LANGUAGES:
        primary_lang = "en"
    extra_langs = [l for l in (data.get("extra_langs") or []) if l in SUPPORTED_LANGUAGES and l != primary_lang]
    interval = max(2, min(10, int(data.get("timebox_interval") or get_setting("default_timebox_interval", "10"))))
    priority = max(1, min(10, int(data.get("priority") or 5)))
    req_resolutions = data.get("resolutions") or []
    gen_subs = bool(data.get("generate_subtitles", True))
    gen_scenes = bool(data.get("generate_scenes", True))
    try:
        conversions = resolve_conversions(data["profile_ids"], me["id"]) if "profile_ids" in data else None
    except ConversionError as e:
        return jsonify({"error": str(e)}), 400

    created_jobs = []
    errors = []

    for rel in rel_paths:
        try:
            src = _safe_resolve(str(inbox_root), str(inbox_root / rel))
            if not src.is_file():
                errors.append({"file": rel, "error": "not_found"})
                continue
            sub_parent = _sanitize_rel_folder(str(Path(rel).parent)) if not target_folder else target_folder
            dest_dir = Path(VIDEOS_PATH) / "RAW"
            if sub_parent:
                dest_dir = dest_dir / sub_parent
            dest_dir.mkdir(parents=True, exist_ok=True)
            still = images.probe(src) if is_image(src.name) else None     # an invalid one stays in the inbox
            dest_file = free_name(dest_dir, _sanitize_filename(src.name))
            shutil.move(str(src), str(dest_file))

            probe = tech.describe(still) if still else _probe_video(dest_file)
            vinfo = (probe.get("video") or {}) if probe else {}
            height = vinfo.get("height")
            final_res = _ensure_proxy_resolution(req_resolutions, height) if conversions is None else []

            folder_display = f"RAW/{sub_parent}" if sub_parent else "RAW"
            video = upsert_video(
                raw_path=str(dest_file),
                play_path=str(dest_file),
                folder=folder_display,
                name=dest_file.stem,
                duration=probe.get("duration") if probe else None,
                width=vinfo.get("width"),
                height=height,
                fps=vinfo.get("fps"),
                size_bytes=dest_file.stat().st_size,
                primary_lang=primary_lang,
                created_by=me["id"],
            )
            if still:
                images.register(video["id"], dest_file, still)
            options = {
                "primary_lang": primary_lang,
                "extra_langs": extra_langs,
                "generate_subtitles": gen_subs,
                "generate_scenes": gen_scenes,
                "timebox_interval": interval,
                "resolutions": final_res,
                "conversions": conversions or [],
            }
            job = create_job(
                video_id=video["id"],
                created_by=me["id"],
                options=options,
                priority=priority,
            )
            created_jobs.append(job)
        except Exception as e:
            errors.append({"file": rel, "error": str(e)})

    return jsonify({"jobs": created_jobs, "errors": errors}), 201


# ── Jobs & Pipeline Control ──────────────────────────────────────────────────

@app.route("/api/jobs", methods=["GET", "POST"])
@login_required
def jobs_collection():
    if request.method == "GET":
        status = request.args.get("status", "").strip() or None
        limit = int(request.args.get("limit", 100))
        keys = ("id", "item_id", "item_type", "item_name", "target", "view", "engine", "error", "created_at",
                "started_at", "finished_at", "prompt_tokens", "completion_tokens")
        creations = [{**{k: c[k] for k in keys}, "status": "completed" if c["status"] == "done" else c["status"]}
                     for c in list_create_activity(load_current_user()["id"], limit=min(limit, 30))]
        me = load_current_user()
        everything = can_see_queue(me)
        return jsonify({"jobs": list_jobs(status=status, limit=limit, created_by=None if everything else me["id"]),
                        "tech": tech.progress() if everything else None, "own_only": not everything,
                        "creations": [c for c in creations if not status or c["status"] == status]})

    me = load_current_user()
    if "write" not in (me.get("scopes") or []) and "admin" not in (me.get("scopes") or []):
        return jsonify({"error": "insufficient_scope"}), 403

    data = request.get_json(silent=True) or {}
    video = None
    if data.get("video_id"):
        video = get_video_by_id(int(data["video_id"]))
    elif data.get("video_path"):
        video = get_video_by_path(data["video_path"])
    if not video:
        return jsonify({"error": "video_not_found"}), 404

    primary_lang = data.get("primary_lang") or get_setting("default_language", "pt-BR")
    if primary_lang not in SUPPORTED_LANGUAGES:
        primary_lang = "en"
    extra_langs = [l for l in (data.get("extra_langs") or []) if l in SUPPORTED_LANGUAGES and l != primary_lang]
    interval = max(2, min(10, int(data.get("timebox_interval") or get_setting("default_timebox_interval", "10"))))
    priority = max(1, min(10, int(data.get("priority") or 5)))
    req_resolutions = data.get("resolutions") or []
    enforce_proxy = bool(data.get("enforce_proxy", True))
    try:
        conversions = resolve_conversions(data["profile_ids"], me["id"]) if "profile_ids" in data else None
    except ConversionError as e:
        return jsonify({"error": str(e)}), 400
    # with `profile_ids` only what was chosen applies (empty list = keep only the original)
    final_res = [] if conversions is not None else (
        _ensure_proxy_resolution(req_resolutions, video.get("height"))
        if enforce_proxy
        else [r for r in req_resolutions if r in _available_downscales(video.get("height"))]
    )

    options = {
        "primary_lang": primary_lang,
        "extra_langs": extra_langs,
        "generate_subtitles": bool(data.get("generate_subtitles", True)),
        "generate_scenes": bool(data.get("generate_scenes", True)),
        "timebox_interval": interval,
        "resolutions": final_res,
        "conversions": conversions or [],
    }
    job = create_job(
        video_id=video["id"],
        created_by=me["id"],
        options=options,
        priority=priority,
    )
    return jsonify({"job": job}), 201


@app.route("/api/jobs/<int:job_id>", methods=["GET"])
@login_required
def job_detail(job_id: int):
    job = get_job_detail(job_id)
    me = load_current_user()
    if not job or (not can_see_queue(me) and job.get("created_by") != me["id"]):
        abort(404)
    return jsonify({"job": job})


@app.route("/api/video/job", methods=["GET"])
@login_required
def video_latest_job():
    video_path = request.args.get("video_path", "").strip()
    if not video_path:
        return jsonify({"job": None})
    return jsonify({"job": get_latest_job_for_video_path(video_path)})


def _control_job_endpoint(job_id: int, action: str):
    me = load_current_user()
    job = get_job_detail(job_id)
    if not job:
        abort(404)
    mine = (None, me["id"]) if can_see_queue(me) else (me["id"],)
    if me["role"] != "admin" and job.get("created_by") not in mine:
        return jsonify({"error": "forbidden"}), 403
    data = request.get_json(silent=True) or {}
    updated = control_job(job_id, action, priority=data.get("priority"))
    return jsonify({"job": updated})


@app.route("/api/jobs/<int:job_id>/pause", methods=["POST"])
@scope_required("write")
def job_pause(job_id: int):
    return _control_job_endpoint(job_id, "pause")


@app.route("/api/jobs/<int:job_id>/resume", methods=["POST"])
@scope_required("write")
def job_resume(job_id: int):
    return _control_job_endpoint(job_id, "resume")


@app.route("/api/jobs/<int:job_id>/cancel", methods=["POST"])
@scope_required("write")
def job_cancel(job_id: int):
    return _control_job_endpoint(job_id, "cancel")


@app.route("/api/jobs/<int:job_id>/retry", methods=["POST"])
@scope_required("write")
def job_retry(job_id: int):
    return _control_job_endpoint(job_id, "retry")


@app.route("/api/jobs/<int:job_id>/priority", methods=["POST"])
@admin_required
def job_priority(job_id: int):
    return _control_job_endpoint(job_id, "priority")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
