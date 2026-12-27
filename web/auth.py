# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""
VidFind authentication and access control (RBAC).
Supports cookie sessions (browser) and Bearer API Key (AI agents / automations).
Roles: 'admin' and 'editor'.
"""

from __future__ import annotations

from functools import wraps
from flask import g, jsonify, redirect, request, session, url_for

from shared.db import authenticate_api_key, get_setting, get_user_by_id


def can_create(user: dict) -> bool:
    """Creative area: admin always; editor follows the choice made for them or the default."""
    if user["role"] == "admin":
        return True
    own = (get_user_by_id(user["id"]) or {}).get("create_access")
    return get_setting("create_editors", "0") == "1" if own is None else own


def can_see_queue(user: dict) -> bool:
    """Whole queue; without this the editor only sees what they uploaded."""
    return user["role"] == "admin" or get_setting("queue_editors", "1") == "1"


def load_current_user() -> dict | None:
    """Resolve authenticated user from Authorization Bearer token or session cookie."""
    if hasattr(g, "_current_user_loaded"):
        return g.current_user

    user = None
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        user = authenticate_api_key(token)
    elif session.get("user_id"):
        u = get_user_by_id(int(session["user_id"]))
        if u and u.get("active"):
            u["auth_type"] = "session"
            u["scopes"] = ["read", "write", "admin"] if u["role"] == "admin" else ["read", "write"]
            user = u
        else:
            session.clear()

    g.current_user = user
    g._current_user_loaded = True
    return user


def _is_api_request() -> bool:
    return (
        request.path.startswith("/api/")
        or request.accept_mimetypes.best == "application/json"
        or bool(request.headers.get("Authorization"))
    )


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = load_current_user()
        if not user:
            if _is_api_request():
                return jsonify({"error": "authentication_required"}), 401
            return redirect(url_for("login_page", next=request.full_path.rstrip("?")))
        return fn(*args, **kwargs)

    return wrapper


def scope_required(scope: str):
    """Require API key scope (session users inherit scopes from role)."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = load_current_user()
            if not user:
                if _is_api_request():
                    return jsonify({"error": "authentication_required"}), 401
                return redirect(url_for("login_page", next=request.full_path.rstrip("?")))
            scopes = user.get("scopes") or []
            if scope not in scopes and "admin" not in scopes:
                return jsonify({"error": "insufficient_scope", "required": scope}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = load_current_user()
        if not user:
            if _is_api_request():
                return jsonify({"error": "authentication_required"}), 401
            return redirect(url_for("login_page", next=request.full_path.rstrip("?")))
        scopes = user.get("scopes") or []
        if user.get("role") != "admin" or "admin" not in scopes:
            if _is_api_request():
                return jsonify({"error": "admin_required"}), 403
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper
