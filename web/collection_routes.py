"""API de Coleções. Qualquer usuário cria; renomear/apagar é do admin ou de quem criou."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from auth import login_required
from shared import collections_registry as collections

bp = Blueprint("collections", __name__)


def _view(c: dict) -> dict:
    return {k: c[k] for k in ("id", "folder", "name", "description", "videos")} | {"can_edit": _can_edit(c)}


def _can_edit(c: dict) -> bool:
    return g.current_user["role"] == "admin" or c["created_by"] == g.current_user["id"]


def _owned(collection_id: int) -> dict:
    c = collections.get(collection_id)
    if not _can_edit(c):
        raise collections.CollectionError("forbidden", 403)
    return c


@bp.errorhandler(collections.CollectionError)
def _error(e):
    return jsonify({"error": e.code}), e.status


@bp.route("/api/collections")
@login_required
def list_all():
    return jsonify({"collections": [_view(c) for c in collections.list_collections()]})


@bp.route("/api/collections", methods=["POST"])
@login_required
def create():
    b = request.get_json(silent=True) or {}
    c = collections.create(b.get("name"), b.get("description"), g.current_user["id"])
    return jsonify({"collection": _view(c)}), 201


@bp.route("/api/collections/<int:collection_id>", methods=["PATCH"])
@login_required
def update(collection_id: int):
    _owned(collection_id)
    b = request.get_json(silent=True) or {}
    return jsonify({"collection": _view(collections.update(collection_id, b.get("name"), b.get("description")))})


@bp.route("/api/collections/<int:collection_id>", methods=["DELETE"])
@login_required
def delete(collection_id: int):
    _owned(collection_id)
    collections.delete(collection_id)
    return jsonify({"deleted": True})
