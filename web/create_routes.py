# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Creation (phase 1): elements, projects and script in scenes.

The admin always uses it; editors when the admin allows: per person (`users.create_access`) or, without a choice, by the
default (setting `create_editors`).
Someone else's item that is not shared answers 404.
"""

from functools import wraps

from flask import Blueprint, jsonify, redirect, render_template, request

from shared import ai, ai_metrics, creation
from shared.db import (
    add_create_item,
    count_running_jobs,
    delete_create_item,
    get_ai_model,
    get_create_elements_by_ids,
    get_create_item,
    get_create_shares,
    get_create_version,
    get_setting,
    list_ai_models_for_role,
    list_create_items,
    list_create_versions,
    list_users,
    projects_using_element,
    element_usage,
    approved_reference,
    set_create_shares,
    set_setting,
    update_create_item,
)
from shared.messages import message
from auth import admin_required, can_create, load_current_user, login_required, scope_required

bp = Blueprint("create", __name__)

TYPES = {"elements": "element", "projects": "project"}
BASE = "/api/create/<any(elements, projects):group>"


def _body() -> dict:
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def _not_found():
    return jsonify({"error": "not_found"}), 404


def creator_required(scope: str):
    def decorator(fn):
        @scope_required(scope)
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not can_create(load_current_user()):
                return jsonify({"error": "creation_disabled"}), 403
            try:
                return fn(*args, **kwargs)
            except creation.CreationError as e:
                return jsonify({"error": str(e)}), 400
        return wrapper
    return decorator


def _view(item: dict) -> dict:
    out = dict(item)
    out.pop("owner_id", None)
    if out["type"] == "project":
        out["elements"] = [{"id": e["id"], "name": e["name"], "kind": e["kind"]}
                           for e in get_create_elements_by_ids(out["data"].get("element_ids", []))]
        for e in out["elements"]:
            e["reference"] = bool(approved_reference(e["id"]))
    else:
        out["reference"] = bool(approved_reference(out["id"]))
    return out


@bp.get("/create")
@login_required
def create_page():
    """The Creative area opens inside the main screen (menu always visible); `embed=1` is its frame."""
    if request.args.get("embed") != "1":
        return redirect("/?tab=criar")
    return render_template("create.html")


@bp.get("/api/create/meta")
@scope_required("read")
def create_meta():
    me = load_current_user()
    return jsonify({
        "enabled": can_create(me), "is_admin": me["role"] == "admin",
        "editors_enabled": get_setting("create_editors", "0") == "1",
        "kinds": creation.KINDS, "outputs": creation.OUTPUTS, "formats": creation.FORMATS,
        "languages": creation.LANGUAGES, "max_generate": creation.MAX_GENERATE,
        "models": [{"id": m["id"], "label": m.get("label") or m["model"]}
                   for m in list_ai_models_for_role(me["role"])],
    })


@bp.patch("/api/create/access")
@admin_required
def create_access():
    value = _body().get("editors_enabled")
    if not isinstance(value, bool):
        return jsonify({"error": "editors_enabled_invalid"}), 400
    set_setting("create_editors", "1" if value else "0")
    return jsonify({"editors_enabled": value})


@bp.get("/api/create/people")
@creator_required("write")
def create_people():
    me = load_current_user()
    return jsonify({"people": [{"id": u["id"], "name": u["name"], "email": u["email"]}
                               for u in list_users() if u.get("active") and u["id"] != me["id"]]})


@bp.get(BASE)
@creator_required("read")
def items_list(group: str):
    me = load_current_user()
    items = list_create_items(me["id"], TYPES[group])
    if group == "projects":     # `?kind=images`: image projects; without it, the video/ebook ones
        wanted = creation.GALLERY if request.args.get("kind") == creation.GALLERY else ""
        items = [i for i in items if i["kind"] == wanted]
    return jsonify({group: [_view(i) for i in items]})


def _check_elements(user_id: int, new_ids: list[int], old_ids: list[int]) -> None:
    """Only an element the person can see gets attached; those already there stay."""
    for eid in new_ids:
        if eid not in old_ids and not get_create_item(eid, user_id, "element"):
            raise creation.CreationError("element_not_found")


@bp.post(BASE)
@creator_required("write")
def items_create(group: str):
    me = load_current_user()
    b = _body()
    name = creation.clean_name(b.get("name"))
    if group == "elements":
        kind = creation.clean_kind(b.get("kind"))
        data = creation.clean_element_data(kind, b.get("data"))
    else:
        kind = creation.GALLERY if b.get("kind") == creation.GALLERY else ""
        raw = b.get("data")
        lang = get_setting("default_language", "en")      # a new project follows the installation language
        if lang in creation.LANGUAGES and (raw is None or isinstance(raw, dict)):
            raw = {"language": lang, **(raw or {})}
        data = creation.clean_project_data(raw)
        _check_elements(me["id"], data["element_ids"], [])
    item = add_create_item(me["id"], TYPES[group], kind, name, data)
    return jsonify({"item": _view(item)}), 201


@bp.get(BASE + "/<int:iid>")
@creator_required("read")
def items_get(group: str, iid: int):
    item = get_create_item(iid, load_current_user()["id"], TYPES[group])
    return jsonify({"item": _view(item)}) if item else _not_found()


@bp.get("/api/create/elements/<int:iid>/usage")
@creator_required("read")
def element_used_in(iid: int):
    me = load_current_user()
    if not get_create_item(iid, me["id"], "element"):
        return _not_found()
    return jsonify(element_usage(iid, me["id"]))


def _editable(group: str, iid: int):
    """(item, None) or (None, error response)."""
    item = get_create_item(iid, load_current_user()["id"], TYPES[group])
    if not item:
        return None, _not_found()
    if item["access"] not in ("owner", "edit"):
        return None, (jsonify({"error": "forbidden"}), 403)
    return item, None


@bp.patch(BASE + "/<int:iid>")
@creator_required("write")
def items_update(group: str, iid: int):
    me = load_current_user()
    cur, err = _editable(group, iid)
    if err:
        return err
    b = _body()
    # two tabs/people: whoever sends `version` does not overwrite an edit they did not see
    if "version" in b and b["version"] != cur["version"]:
        return jsonify({"error": "version_conflict", "version": cur["version"]}), 409
    name = creation.clean_name(b["name"]) if "name" in b else None
    data = None
    if "data" in b:
        if group == "elements":
            data = creation.clean_element_data(cur["kind"], b["data"])
        else:
            data = creation.clean_project_data(b["data"], cur["data"])
            _check_elements(me["id"], data["element_ids"], cur["data"].get("element_ids", []))
    item = update_create_item(iid, me["id"], TYPES[group], name=name, data=data)
    return jsonify({"item": _view(item)}) if item else _not_found()


@bp.delete(BASE + "/<int:iid>")
@creator_required("write")
def items_delete(group: str, iid: int):
    me = load_current_user()
    cur = get_create_item(iid, me["id"], TYPES[group])
    if not cur:
        return _not_found()
    if cur["access"] != "owner":
        return jsonify({"error": "forbidden"}), 403
    if group == "elements":
        used = projects_using_element(iid)
        if used:
            return jsonify({"error": "element_in_use", "projects": used}), 409
    delete_create_item(iid, me["id"])
    from create_image_routes import drop_files   # late import: avoids a cycle
    drop_files(iid)
    return jsonify({"ok": True})


@bp.post(BASE + "/<int:iid>/duplicate")
@creator_required("write")
def items_duplicate(group: str, iid: int):
    me = load_current_user()
    src = get_create_item(iid, me["id"], TYPES[group])
    if not src:
        return _not_found()
    name = creation.clean_name(_body().get("name") or f"{src['name'][:100]} (copy)")
    item = add_create_item(me["id"], src["type"], src["kind"], name, src["data"], note=message("note_copied_item", id=iid))
    return jsonify({"item": _view(item)}), 201


@bp.get(BASE + "/<int:iid>/versions")
@creator_required("read")
def items_versions(group: str, iid: int):
    v = list_create_versions(iid, load_current_user()["id"], TYPES[group])
    return jsonify({"versions": v}) if v is not None else _not_found()


@bp.post(BASE + "/<int:iid>/restore/<int:version>")
@creator_required("write")
def items_restore(group: str, iid: int, version: int):
    me = load_current_user()
    _, err = _editable(group, iid)
    if err:
        return err
    old = get_create_version(iid, version)
    if not old:
        return _not_found()
    item = update_create_item(iid, me["id"], TYPES[group], name=old["name"], data=old["data"],
                              note=message("note_restored", version=version))
    return jsonify({"item": _view(item)}) if item else _not_found()


@bp.get(BASE + "/<int:iid>/shares")
@creator_required("write")
def items_shares_get(group: str, iid: int):
    s = get_create_shares(iid, load_current_user()["id"], TYPES[group])
    return jsonify({"shares": s}) if s is not None else _not_found()


@bp.put(BASE + "/<int:iid>/shares")
@creator_required("write")
def items_shares_set(group: str, iid: int):
    shares = _body().get("shares")
    if not isinstance(shares, list):
        return jsonify({"error": "shares_invalid"}), 400
    s = set_create_shares(iid, load_current_user()["id"], TYPES[group], [x for x in shares if isinstance(x, dict)])
    return jsonify({"shares": s}) if s is not None else _not_found()


# ── Script ───────────────────────────────────────────────────────────────────

def _model(me: dict, model_id):
    allowed = list_ai_models_for_role(me["role"])
    if model_id is None:
        return allowed[0] if allowed else None
    return next((m for m in allowed if m["id"] == model_id), None)


def _ask_scenes(me: dict, model: dict, messages: list[dict], elements: list[dict]):
    """Calls the model with a second attempt. Returns (scenes, None) or (None, error response)."""
    full = get_ai_model(model["id"])
    provider = {"api_type": full["provider_api_type"], "base_url": full["provider_base_url"]}
    meter = ai_metrics.Meter("script", me["id"], model["id"], full["model"],
                             queue_busy=full["provider_kind"] == "local" and count_running_jobs() > 0)
    chat = meter.wrap(ai.chat)
    reason = ""
    for _ in range(2):
        try:
            text = ai.message_text(chat(provider, full["model"], messages, temperature=0.6))
        except Exception:
            meter.finish("error")
            return None, (jsonify({"error": "model_failed"}), 502)
        try:
            scenes = creation.parse_script(text, elements)
            meter.finish()
            return scenes, None
        except creation.CreationError as e:
            reason = str(e)
            messages = messages + [{"role": "assistant", "content": text[:2000]},
                                   {"role": "user", "content": f"Answer refused ({reason}). Answer only the valid JSON."}]
    meter.finish("error")
    return None, (jsonify({"error": "script_rejected", "reason": reason}), 422)


def _script_context(iid: int):
    """(project, model, elements, None) or (..., error response)."""
    me = load_current_user()
    project, err = _editable("projects", iid)
    if err:
        return None, None, None, err
    if not project["data"].get("plot"):
        return None, None, None, (jsonify({"error": "plot_required"}), 400)
    model = _model(me, _body().get("model_id"))
    if not model:
        return None, None, None, (jsonify({"error": "no_model"}), 400)
    return project, model, get_create_elements_by_ids(project["data"]["element_ids"]), None


def _save_scenes(project: dict, scenes: list[dict], note: str):
    """Saves only if nobody touched the project while the model was writing."""
    me = load_current_user()
    now = get_create_item(project["id"], me["id"], "project")
    if not now:
        return _not_found()
    if now["version"] != project["version"]:
        return jsonify({"error": "version_conflict", "version": now["version"]}), 409
    data = creation.clean_project_data({"scenes": scenes}, now["data"])
    item = update_create_item(project["id"], me["id"], "project", data=data, note=note)
    return jsonify({"item": _view(item)}) if item else _not_found()


@bp.post("/api/create/projects/<int:iid>/script")
@creator_required("write")
def project_script(iid: int):
    b = _body()
    project, model, elements, err = _script_context(iid)
    if err:
        return err
    if any(s["approved"] for s in project["data"]["scenes"]) and b.get("replace_approved") is not True:
        return jsonify({"error": "has_approved_scenes"}), 409
    try:
        count = min(creation.MAX_GENERATE, max(1, int(b.get("count") or 6)))
    except (TypeError, ValueError):
        return jsonify({"error": "count_invalid"}), 400
    instruction = str(b.get("instruction") or "").strip()[:creation.MAX_FIELD]
    messages = creation.script_messages(project, elements, count, instruction)
    scenes, err = _ask_scenes(load_current_user(), model, messages, elements)
    return err or _save_scenes(project, scenes[:count], "roteiro gerado por IA")


@bp.post("/api/create/projects/<int:iid>/scenes/<sid>/rewrite")
@creator_required("write")
def project_scene_rewrite(iid: int, sid: str):
    project, model, elements, err = _script_context(iid)
    if err:
        return err
    scenes = project["data"]["scenes"]
    scene = next((s for s in scenes if s["id"] == sid), None)
    if not scene:
        return _not_found()
    instruction = str(_body().get("instruction") or "").strip()[:creation.MAX_FIELD]
    messages = creation.rewrite_messages(project, elements, scene, instruction)
    new, err = _ask_scenes(load_current_user(), model, messages, elements)
    if err:
        return err
    # the redone scene keeps the id and needs approval again
    new_scene = {**new[0], "id": sid, "approved": False}
    return _save_scenes(project, [new_scene if s["id"] == sid else s for s in scenes], message("note_scene_redone", scene=sid))
