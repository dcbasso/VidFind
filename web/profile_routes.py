# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Perfil do usuário: dados da conta, troca de senha e preferências (ex.: modo debug)."""

from flask import Blueprint, jsonify, render_template, request

from shared.db import USER_PREF_KEYS, authenticate_user, get_user_prefs, set_user_pref, update_user
from auth import load_current_user, login_required

bp = Blueprint("profile", __name__)

MIN_PASSWORD = 6          # mesmo mínimo do cadastro


@bp.get("/profile")
@login_required
def profile_page():
    return render_template("profile.html")


@bp.get("/api/me/prefs")
@login_required
def prefs_get():
    return jsonify({"prefs": get_user_prefs(load_current_user()["id"])})


@bp.patch("/api/me/prefs")
@login_required
def prefs_patch():
    me = load_current_user()
    d = request.get_json(silent=True) or {}
    for k, v in d.items():
        if k not in USER_PREF_KEYS or not isinstance(v, bool):
            return jsonify({"error": "invalid_pref"}), 400
    for k, v in d.items():
        set_user_pref(me["id"], k, v)
    return jsonify({"prefs": get_user_prefs(me["id"])})


@bp.patch("/api/me/profile")
@login_required
def profile_patch():
    """Muda nome e/ou senha. Trocar a senha exige a senha atual e só vale em sessão de navegador."""
    me = load_current_user()
    if me.get("auth_type") != "session":
        return jsonify({"error": "session_required"}), 403
    d = request.get_json(silent=True) or {}
    name = str(d.get("name") or "").strip()
    new_pw = str(d.get("new_password") or "")
    if "name" in d and not (1 <= len(name) <= 80):
        return jsonify({"error": "invalid_name"}), 400
    if new_pw:
        if len(new_pw) < MIN_PASSWORD:
            return jsonify({"error": "weak_password"}), 400
        if not authenticate_user(me["email"], str(d.get("current_password") or "")):
            return jsonify({"error": "wrong_password"}), 403
    user = update_user(me["id"], name=name if "name" in d else None, password=new_pw or None)
    return jsonify({"user": {k: user[k] for k in ("id", "email", "name", "role")}})
