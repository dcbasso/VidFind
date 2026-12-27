# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Conversion profiles: the system ones apply to everyone (read-only); personal ones belong to each user."""

import json

from flask import Blueprint, jsonify, request

from shared import conversion
from shared.db import (
    create_conversion_profile,
    delete_conversion_profile,
    get_conversion_profile,
    get_setting,
    list_conversion_profiles,
    update_conversion_profile,
)
from auth import load_current_user, scope_required

bp = Blueprint("conversion", __name__)


def _body() -> dict:
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _server() -> dict:
    """What the "Automatic" profile does on this server, so the screen can explain before the user chooses."""
    try:
        codecs = json.loads(get_setting("conversion_gpu", "") or "{}").get("codecs") or []
    except ValueError:
        codecs = []
    policy, force = get_setting("conversion_device", "auto"), get_setting("conversion_force_cpu", "0") == "1"
    auto = {c: conversion.resolve_device("auto", policy, force, c, codecs)[0] for c in conversion.CODECS}
    return {"gpu_codecs": codecs, "force_cpu": force, "auto": auto}


def _not_found():
    return jsonify({"error": "not_found"}), 404


def _create(user_id: int, name, spec):
    try:
        p = create_conversion_profile(user_id, conversion.clean_name(name), conversion.clean_spec(spec))
    except conversion.ConversionError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"profile": p}), 201


@bp.get("/api/conversion-profiles")
@scope_required("read")
def profiles_list():
    profiles = list_conversion_profiles(load_current_user()["id"])
    token = get_setting("default_proxy_resolution", "720p")
    return jsonify({
        "profiles": profiles,
        "default_ids": [p["id"] for p in profiles if p["system"] and p["spec"].get("token") == token],
        "options": {"codec": conversion.CODECS, "height": conversion.HEIGHTS, "quality": list(conversion.QUALITIES["h264"]),
                    "speed": conversion.SPEEDS, "fps": conversion.FPS, "audio_kbps": conversion.AUDIO_KBPS,
                    "crf": conversion.CRF_RANGE, "crf_by_quality": conversion.QUALITIES,
                    "device": conversion.PROFILE_DEVICES},
        "server": _server(),
        "max_per_video": conversion.MAX_PER_VIDEO,
    })


@bp.post("/api/conversion-profiles")
@scope_required("write")
def profiles_create():
    b = _body()
    return _create(load_current_user()["id"], b.get("name"), b.get("spec"))


@bp.patch("/api/conversion-profiles/<int:pid>")
@scope_required("write")
def profiles_update(pid: int):
    me, b = load_current_user(), _body()
    cur = get_conversion_profile(pid, me["id"])
    if not cur:
        return _not_found()
    if cur["system"]:
        return jsonify({"error": "system_profile"}), 403
    try:
        name = conversion.clean_name(b["name"]) if "name" in b else cur["name"]
        spec = conversion.clean_spec({**cur["spec"], **b["spec"]} if isinstance(b.get("spec"), dict) else b.get("spec", cur["spec"]))
    except conversion.ConversionError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"profile": update_conversion_profile(pid, me["id"], name, spec)})


@bp.delete("/api/conversion-profiles/<int:pid>")
@scope_required("write")
def profiles_delete(pid: int):
    me = load_current_user()
    cur = get_conversion_profile(pid, me["id"])
    if not cur:
        return _not_found()
    if cur["system"]:
        return jsonify({"error": "system_profile"}), 403
    delete_conversion_profile(pid, me["id"])
    return jsonify({"ok": True})


@bp.post("/api/conversion-profiles/<int:pid>/duplicate")
@scope_required("write")
def profiles_duplicate(pid: int):
    me = load_current_user()
    cur = get_conversion_profile(pid, me["id"])
    if not cur:
        return _not_found()
    return _create(me["id"], _body().get("name") or f"{cur['name'][:52]} (2)", cur["spec"])
