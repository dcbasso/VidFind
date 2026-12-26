# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Motores de upscaling: estado de cada um neste servidor e, para o admin, o padrão e o que fica ligado."""

import json

from flask import Blueprint, jsonify, request

from shared import upscaling
from shared.db import get_setting, set_setting
from auth import load_current_user, scope_required

bp = Blueprint("upscaling", __name__)


def server_state() -> dict:
    try:
        hw = json.loads(get_setting("upscale_hardware", "") or "{}")
    except ValueError:
        hw = {}
    health = upscaling.service_health() or {}
    hw = health.get("hardware") or hw           # o que vale é a placa que o serviço enxerga
    return {"hardware": hw, "tested": bool(hw), "service": health.get("engines") or [],
            "service_images": bool(health.get("images")),
            "default": get_setting("upscale_default", upscaling.AUTO),
            "disabled": upscaling.parse_disabled(get_setting("upscale_disabled", "[]"))}


def resolve_choice(choice, content: str) -> str | None:
    st = server_state()
    return upscaling.resolve(choice, st["default"], content, st["hardware"], st["disabled"], st["service"])


def _view() -> dict:
    st = server_state()
    return {
        "engines": upscaling.catalog(st["hardware"], st["disabled"], st["service"]),
        "default": st["default"],
        "auto": {c: upscaling.resolve(None, st["default"], c, st["hardware"], st["disabled"], st["service"]) for c in upscaling.CONTENTS},
        "heights": upscaling.HEIGHTS,
        "hardware": {**st["hardware"], "tested": st["tested"]},
    }


@bp.get("/api/upscaling")
@scope_required("read")
def upscaling_get():
    return jsonify(_view())


@bp.patch("/api/upscaling")
@scope_required("write")
def upscaling_patch():
    if load_current_user()["role"] != "admin":
        return jsonify({"error": "admin_required"}), 403
    d = request.get_json(silent=True) or {}
    st = server_state()
    disabled = st["disabled"]
    if "disabled" in d:
        ids = d["disabled"]
        if not isinstance(ids, list) or any(i not in upscaling.ENGINES or i == upscaling.FALLBACK for i in ids):
            return jsonify({"error": "disabled_invalid"}), 400
        disabled = sorted(set(ids))
    default = d.get("default", st["default"])
    if "default" in d and default != upscaling.AUTO:
        if default not in upscaling.ENGINES:
            return jsonify({"error": "default_invalid"}), 400
        if upscaling.resolve(default, upscaling.AUTO, "real", st["hardware"], disabled, st["service"]) != default:
            return jsonify({"error": "engine_unavailable"}), 409
    set_setting("upscale_disabled", json.dumps(disabled))
    set_setting("upscale_default", default)
    return jsonify(_view())
