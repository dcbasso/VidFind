# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Rotas de provedores/modelos de IA. Admin gerencia; qualquer usuário logado
lista os modelos liberados para o seu perfil."""

import sqlite3
import time

from flask import Blueprint, jsonify, request

from shared import ai
from shared.db import (
    AI_API_TYPES,
    add_ai_model,
    create_ai_provider,
    delete_ai_model,
    delete_ai_provider,
    get_ai_model,
    get_ai_provider,
    list_ai_models_for_role,
    list_ai_providers,
    update_ai_model,
    update_ai_provider,
)
from auth import admin_required, load_current_user, login_required

bp = Blueprint("ai", __name__)


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _valid_url(url: str) -> bool:
    return url.startswith(("http://", "https://")) and len(url) > 8


@bp.get("/api/ai/models")
@login_required
def ai_models_for_me():
    me = load_current_user()
    return jsonify({"models": list_ai_models_for_role(me["role"])})


@bp.get("/api/ai/providers")
@admin_required
def ai_providers_list():
    return jsonify({"providers": list_ai_providers(), "api_types": list(AI_API_TYPES)})


@bp.post("/api/ai/providers")
@admin_required
def ai_provider_create():
    d = _body()
    name = str(d.get("name", "")).strip()
    api_type = d.get("api_type")
    url = str(d.get("base_url", "")).strip()
    if not name or api_type not in AI_API_TYPES or not _valid_url(url):
        return jsonify({"error": "invalid_provider"}), 400
    try:
        return jsonify({"provider": create_ai_provider(name, api_type, url)}), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "name_taken"}), 409


@bp.patch("/api/ai/providers/<int:pid>")
@admin_required
def ai_provider_update(pid: int):
    d = _body()
    url = d.get("base_url")
    if url is not None and not _valid_url(str(url).strip()):
        return jsonify({"error": "invalid_url"}), 400
    try:
        prov = update_ai_provider(
            pid,
            name=d.get("name") if d.get("name") else None,
            base_url=url,
            enabled=d.get("enabled") if isinstance(d.get("enabled"), bool) else None,
        )
    except sqlite3.IntegrityError:
        return jsonify({"error": "name_taken"}), 409
    if not prov:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"provider": prov})


@bp.delete("/api/ai/providers/<int:pid>")
@admin_required
def ai_provider_delete(pid: int):
    if not delete_ai_provider(pid):
        return jsonify({"error": "not_found"}), 404
    return jsonify({"ok": True})


@bp.post("/api/ai/providers/<int:pid>/discover")
@admin_required
def ai_provider_discover(pid: int):
    prov = get_ai_provider(pid)
    if not prov:
        return jsonify({"error": "not_found"}), 404
    try:
        return jsonify({"models": ai.discover_models(prov)})
    except Exception as exc:  # servidor fora do ar, URL errada, resposta inesperada
        return jsonify({"error": "unreachable", "detail": str(exc)[:300]}), 502


@bp.post("/api/ai/providers/<int:pid>/models")
@admin_required
def ai_model_add(pid: int):
    if not get_ai_provider(pid):
        return jsonify({"error": "not_found"}), 404
    d = _body()
    model = str(d.get("model", "")).strip()
    if not model:
        return jsonify({"error": "invalid_model"}), 400
    try:
        m = add_ai_model(pid, model, d.get("label") or model,
                         roles=d.get("roles", ["admin", "editor"]),
                         is_default=bool(d.get("is_default")))
    except sqlite3.IntegrityError:
        return jsonify({"error": "model_exists"}), 409
    return jsonify({"model": m}), 201


@bp.patch("/api/ai/models/<int:mid>")
@admin_required
def ai_model_update(mid: int):
    d = _body()
    m = update_ai_model(
        mid,
        label=d.get("label") if d.get("label") else None,
        roles=d.get("roles"),
        is_default=d.get("is_default") if isinstance(d.get("is_default"), bool) else None,
        enabled=d.get("enabled") if isinstance(d.get("enabled"), bool) else None,
    )
    if not m:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"model": m})


@bp.delete("/api/ai/models/<int:mid>")
@admin_required
def ai_model_delete(mid: int):
    if not delete_ai_model(mid):
        return jsonify({"error": "not_found"}), 404
    return jsonify({"ok": True})


@bp.post("/api/ai/models/<int:mid>/test")
@admin_required
def ai_model_test(mid: int):
    m = get_ai_model(mid)
    if not m:
        return jsonify({"error": "not_found"}), 404
    prov = {"api_type": m["provider_api_type"], "base_url": m["provider_base_url"]}
    t0 = time.time()
    try:
        resp = ai.chat(prov, m["model"], [{"role": "user", "content": "Responda apenas: ok"}],
                       max_tokens=16, timeout=120)
        return jsonify({"ok": True, "reply": ai.message_text(resp)[:200],
                        "seconds": round(time.time() - t0, 1)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)[:300]}), 502
