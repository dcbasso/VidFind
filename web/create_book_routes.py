# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Ebook (phase 3): outline and chapters written by AI, enabling of formats and export.

Who can: whoever uses the Create area and, if an editor, only with `ebook_editors` turned on by the admin.
Writing requires editing the project; exporting requires seeing it.
"""

import io
import json
import re
from functools import wraps

from flask import Blueprint, jsonify, request, send_file

from shared import ai, ai_metrics, creation, ebook, imagegen, video
from shared.db import (
    add_create_image,
    count_pending_images,
    count_running_jobs,
    get_ai_model,
    get_create_elements_by_ids,
    get_create_item,
    get_setting,
    list_create_images,
    set_setting,
    update_create_item,
    utc_now,
)
from shared.messages import message
from auth import admin_required, load_current_user
from create_image_routes import MAX_PENDING, _view as _image_view
from create_routes import _model, creator_required

bp = Blueprint("create_book", __name__)

PROJECT = "/api/create/projects/<int:iid>/book"


def settings() -> dict:
    formats = get_setting("ebook_formats", ",".join(ebook.FORMATS)).split(",")
    return {"editors": get_setting("ebook_editors", "1") == "1",
            "formats": [f for f in ebook.FORMATS if f in formats]}


def book_required(scope: str):
    def decorator(fn):
        @creator_required(scope)
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if load_current_user()["role"] != "admin" and not settings()["editors"]:
                return jsonify({"error": "ebook_disabled"}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@bp.get("/api/create/ebook")
@creator_required("read")
def ebook_meta():
    s = settings()
    me = load_current_user()
    return jsonify({**s, "all_formats": ebook.FORMATS, "templates": creation.TEMPLATES,
                    "enabled": me["role"] == "admin" or s["editors"]})


@bp.patch("/api/create/ebook")
@admin_required
def ebook_settings():
    b = request.get_json(silent=True) or {}
    if "editors" in b:
        if not isinstance(b["editors"], bool):
            return jsonify({"error": "editors_invalid"}), 400
        set_setting("ebook_editors", "1" if b["editors"] else "0")
    if "formats" in b:
        if not isinstance(b["formats"], list) or any(f not in ebook.FORMATS for f in b["formats"]):
            return jsonify({"error": "formats_invalid"}), 400
        set_setting("ebook_formats", ",".join(b["formats"]))
    return jsonify(settings())


def _project(iid: int, write: bool):
    item = get_create_item(iid, load_current_user()["id"], "project")
    if not item:
        return None, (jsonify({"error": "not_found"}), 404)
    if write and item["access"] not in ("owner", "edit"):
        return None, (jsonify({"error": "forbidden"}), 403)
    # projects saved before the ebook have no `book`
    item["data"] = creation.clean_project_data({}, item["data"])
    return item, None


def _number(body: dict, key: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(body.get(key) or default)))
    except (TypeError, ValueError):
        raise creation.CreationError(f"{key}_invalid")


def _ask(kind: str, model: dict, messages: list[dict], parse):
    """Calls the model with a second attempt. Returns (result, None) or (None, error)."""
    me = load_current_user()
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    meter = ai_metrics.Meter(kind, me["id"], model["id"], full["model"],
                             queue_busy=full["provider_kind"] == "local" and count_running_jobs() > 0)
    chat = meter.wrap(ai.chat)
    reason = ""
    for _ in range(2):
        try:
            text = ai.message_text(chat(provider, full["model"], messages, temperature=0.7))
        except Exception:
            meter.finish("error")
            return None, (jsonify({"error": "model_failed"}), 502)
        try:
            result = parse(text)
            meter.finish()
            return result, None
        except creation.CreationError as e:
            reason = str(e)
            messages = messages + [{"role": "assistant", "content": text[:2000]},
                                   {"role": "user", "content": f"Answer refused ({reason}). Follow the requested format."}]
    meter.finish("error")
    return None, (jsonify({"error": "script_rejected", "reason": reason}), 422)


def _save(project: dict, book: dict, note: str):
    """Saves only if nobody touched the project while the model was writing."""
    me = load_current_user()
    now = get_create_item(project["id"], me["id"], "project")
    if not now:
        return jsonify({"error": "not_found"}), 404
    if now["version"] != project["version"]:
        return jsonify({"error": "version_conflict", "version": now["version"]}), 409
    data = creation.clean_project_data({"book": book}, now["data"])
    item = update_create_item(project["id"], me["id"], "project", data=data, note=note)
    from create_routes import _view
    return jsonify({"item": _view(item)})


def _context(iid: int):
    project, err = _project(iid, True)
    if err:
        return None, None, None, err
    if not project["data"]["plot"]:
        return None, None, None, (jsonify({"error": "plot_required"}), 400)
    model = _model(load_current_user(), (request.get_json(silent=True) or {}).get("model_id"))
    if not model:
        return None, None, None, (jsonify({"error": "no_model"}), 400)
    return project, model, get_create_elements_by_ids(project["data"]["element_ids"]), None


@bp.post(PROJECT + "/outline")
@book_required("write")
def outline(iid: int):
    b = request.get_json(silent=True) or {}
    project, model, elements, err = _context(iid)
    if err:
        return err
    book = project["data"]["book"]
    if any(c["text"] for c in book["chapters"]) and b.get("replace") is not True:
        return jsonify({"error": "has_chapters"}), 409
    count = _number(b, "count", 5, 1, creation.MAX_CHAPTERS)
    messages = ebook.outline_messages(project, elements, count, str(b.get("instruction") or "")[:creation.MAX_FIELD])
    chapters, err = _ask("book_outline", model, messages, lambda t: ebook.parse_outline(t, elements, count))
    return err or _save(project, {**book, "chapters": chapters}, message("note_outline"))


@bp.post(PROJECT + "/chapters/<cid>/write")
@book_required("write")
def write_chapter(iid: int, cid: str):
    b = request.get_json(silent=True) or {}
    project, model, elements, err = _context(iid)
    if err:
        return err
    book = project["data"]["book"]
    index = next((i for i, c in enumerate(book["chapters"]) if c["id"] == cid), None)
    if index is None:
        return jsonify({"error": "not_found"}), 404
    words = _number(b, "words", 300, 80, 1500)
    messages = ebook.chapter_messages(project, elements, index, words,
                                      str(b.get("instruction") or "").strip()[:creation.MAX_FIELD])
    result, err = _ask("book_chapter", model, messages, ebook.parse_chapter)
    if err:
        return err
    text, summary = result
    chapters = list(book["chapters"])
    # the summary of what was actually written feeds the following chapters
    chapters[index] = {**chapters[index], "text": text, "summary": summary or chapters[index]["summary"],
                       "approved": False}
    return _save(project, {**book, "chapters": chapters}, message("note_chapter", number=index + 1))


def _assemble(project: dict) -> dict:
    """Book ready to export: only approved illustrations go in."""
    d = project["data"]
    approved = {i["scene_id"]: i for i in list_create_images(project["id"])
                if i["target"] == "scene" and i["approved"] and i["status"] == "done"}
    used_engines = set()

    def image(key: str) -> bytes | None:
        img = approved.get(key)
        path = img and imagegen.folder(project["id"]) / img["file"]
        if not path or not path.is_file():
            return None
        if img["engine"] in imagegen.ENGINES:
            used_engines.add(imagegen.ENGINES[img["engine"]]["label"])
        return path.read_bytes()

    chapters = [{"title": c["title"], "text": c["text"], "image": image(c["id"])}
                for c in d["book"]["chapters"] if c["text"]]
    cover = image("cover")
    return {"id": project["id"], "title": project["name"], "author": d["book"]["author"], "language": d["language"],
            "template": d["book"]["template"], "cover": cover, "chapters": chapters,
            "engines": sorted(used_engines), "modified": utc_now()}


@bp.get(PROJECT + "/export/<any(pdf, epub, html):fmt>")
@book_required("read")
def export(iid: int, fmt: str):
    if fmt not in settings()["formats"]:
        return jsonify({"error": "format_disabled"}), 403
    project, err = _project(iid, False)
    if err:
        return err
    book = _assemble(project)
    if not book["chapters"]:
        return jsonify({"error": "no_chapters"}), 400
    data = ebook.EXPORTERS[fmt](book)
    name = re.sub(r"[^\w -]+", "", project["name"]).strip() or f"ebook-{iid}"
    return send_file(io.BytesIO(data), mimetype=ebook.MIME[fmt], as_attachment=True, download_name=f"{name}.{fmt}")


@bp.post(PROJECT + "/audiobook")
@book_required("write")
def audiobook(iid: int):
    """Queues the narration of the book: {format?: m4b|mp3, voice?}."""
    if "audiobook" not in settings()["formats"]:
        return jsonify({"error": "format_disabled"}), 403
    project, err = _project(iid, True)
    if err:
        return err
    b = request.get_json(silent=True) or {}
    d = project["data"]
    fmt = b.get("format") or "m4b"
    if fmt not in video.AUDIOBOOK_FORMATS:
        return jsonify({"error": "format_invalid"}), 400
    voice = b.get("voice") or video.VOICES[d["language"]][0]
    if voice not in video.VOICES[d["language"]]:
        return jsonify({"error": "voice_invalid"}), 400
    chapters = [{"title": c["title"], "text": c["text"]} for c in d["book"]["chapters"] if c["text"]]
    if not chapters:
        return jsonify({"error": "no_chapters"}), 400
    if not video.tts_ready():
        return jsonify({"error": "tts_not_installed"}), 409
    me = load_current_user()
    if count_pending_images(me["id"]) >= MAX_PENDING:
        return jsonify({"error": "too_many_pending"}), 429
    cover = next((i["id"] for i in list_create_images(iid) if i["target"] == "scene" and i["scene_id"] == "cover"
                  and i["approved"] and i["status"] == "done"), None)
    spec = {"format": fmt, "voice": voice, "language": d["language"], "title": project["name"],
            "author": d["book"]["author"], "comment": ebook.LABELS[d["language"]]["ai"], "cover": cover,
            "chapters": chapters}
    made = add_create_image(iid, me["id"], "audiobook", engine="tts", view=fmt, prompt=json.dumps(spec, ensure_ascii=False))
    return jsonify({"images": [_image_view(made)]}), 202
