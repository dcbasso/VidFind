# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Recipes: reusable edit requests. The owner edits/shares/deletes; whoever has 'edit' edits; 'use' only reads/copies."""

from flask import Blueprint, Response, jsonify, request

from shared import recipes
from shared.db import (
    create_ai_recipe,
    delete_ai_recipe,
    duplicate_ai_recipe,
    get_ai_recipe,
    get_ai_recipe_shares,
    list_ai_recipe_versions,
    list_ai_recipes,
    list_users,
    restore_ai_recipe_version,
    set_ai_recipe_shares,
    update_ai_recipe,
)
from auth import load_current_user, scope_required

bp = Blueprint("recipes", __name__)


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _not_found():
    # 404 also for "exists but is not yours": does not reveal other people's recipes
    return jsonify({"error": "not_found"}), 404


def _err(e: recipes.RecipeError):
    return jsonify({"error": str(e)}), 400


def _view(r: dict) -> dict:
    """Recipe ready for the API: only the owner sees the owner's id (without leaking the e-mail)."""
    r = dict(r)
    r.pop("owner_id", None)
    return r


@bp.get("/api/recipes")
@scope_required("read")
def recipes_list():
    me = load_current_user()
    return jsonify({"recipes": [_view(r) for r in list_ai_recipes(me["id"])], "fields": recipes.FIELD_KEYS})


@bp.get("/api/recipes/people")
@scope_required("write")
def recipes_people():
    """Who can receive a share (active users, except me)."""
    me = load_current_user()
    return jsonify({"people": [{"id": u["id"], "name": u["name"], "email": u["email"]}
                               for u in list_users() if u.get("active") and u["id"] != me["id"]]})


@bp.post("/api/recipes")
@scope_required("write")
def recipes_create():
    me = load_current_user()
    b = _body()
    try:
        r = create_ai_recipe(me["id"], recipes.clean_name(b.get("name")), recipes.clean_description(b.get("description")),
                             recipes.clean_content(b.get("content")))
    except recipes.RecipeError as e:
        return _err(e)
    return jsonify({"recipe": _view(r)}), 201


@bp.get("/api/recipes/<int:rid>")
@scope_required("read")
def recipes_get(rid: int):
    me = load_current_user()
    r = get_ai_recipe(rid, me["id"])
    if not r:
        return _not_found()
    fmt = request.args.get("format", "json")
    if fmt in ("md", "markdown"):
        return Response(recipes.to_markdown(r, request.args.get("lang", "en")), mimetype="text/markdown; charset=utf-8")
    return jsonify({"recipe": _view(r)})


@bp.patch("/api/recipes/<int:rid>")
@scope_required("write")
def recipes_update(rid: int):
    me = load_current_user()
    b = _body()
    try:
        name = recipes.clean_name(b["name"]) if "name" in b else None
        desc = recipes.clean_description(b["description"]) if "description" in b else None
        content = recipes.clean_content(b["content"]) if "content" in b else None
    except recipes.RecipeError as e:
        return _err(e)
    cur = get_ai_recipe(rid, me["id"])
    if not cur:
        return _not_found()
    if cur["access"] not in ("owner", "edit"):
        return jsonify({"error": "forbidden"}), 403
    r = update_ai_recipe(rid, me["id"], name=name, description=desc, content=content, note=str(b.get("note") or "")[:200])
    return jsonify({"recipe": _view(r)})


@bp.delete("/api/recipes/<int:rid>")
@scope_required("write")
def recipes_delete(rid: int):
    me = load_current_user()
    cur = get_ai_recipe(rid, me["id"])
    if not cur:
        return _not_found()
    if cur["access"] != "owner":
        return jsonify({"error": "forbidden"}), 403
    delete_ai_recipe(rid, me["id"])
    return jsonify({"ok": True})


@bp.post("/api/recipes/<int:rid>/duplicate")
@scope_required("write")
def recipes_duplicate(rid: int):
    me = load_current_user()
    try:
        name = recipes.clean_name(_body()["name"]) if "name" in _body() else None
    except recipes.RecipeError as e:
        return _err(e)
    r = duplicate_ai_recipe(rid, me["id"], name)
    return (jsonify({"recipe": _view(r)}), 201) if r else _not_found()


@bp.get("/api/recipes/<int:rid>/versions")
@scope_required("read")
def recipes_versions(rid: int):
    me = load_current_user()
    v = list_ai_recipe_versions(rid, me["id"])
    return jsonify({"versions": v}) if v is not None else _not_found()


@bp.post("/api/recipes/<int:rid>/restore/<int:version>")
@scope_required("write")
def recipes_restore(rid: int, version: int):
    me = load_current_user()
    cur = get_ai_recipe(rid, me["id"])
    if not cur:
        return _not_found()
    if cur["access"] not in ("owner", "edit"):
        return jsonify({"error": "forbidden"}), 403
    r = restore_ai_recipe_version(rid, me["id"], version)
    return jsonify({"recipe": _view(r)}) if r else _not_found()


@bp.get("/api/recipes/<int:rid>/shares")
@scope_required("write")
def recipes_shares_get(rid: int):
    me = load_current_user()
    s = get_ai_recipe_shares(rid, me["id"])
    return jsonify({"shares": s}) if s is not None else _not_found()


@bp.put("/api/recipes/<int:rid>/shares")
@scope_required("write")
def recipes_shares_set(rid: int):
    me = load_current_user()
    shares = _body().get("shares")
    if not isinstance(shares, list):
        return jsonify({"error": "shares_invalid"}), 400
    s = set_ai_recipe_shares(rid, me["id"], [x for x in shares if isinstance(x, dict)])
    return jsonify({"shares": s}) if s is not None else _not_found()
