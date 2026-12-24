# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Rotas de provedores/modelos de IA. Admin gerencia; qualquer usuário logado
lista os modelos liberados para o seu perfil."""

import sqlite3
import time

from flask import Blueprint, Response, jsonify, request

from shared import ai
from shared.db import (
    get_all_settings,
    set_setting,
    AI_API_TYPES,
    add_ai_model,
    create_ai_provider,
    delete_ai_model,
    delete_ai_provider,
    get_ai_model,
    get_ai_provider,
    list_ai_metrics,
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


def _median(vals: list[float]):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else round((vals[mid - 1] + vals[mid]) / 2, 2)


def _avg(vals: list[float]):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


@bp.get("/api/ai/metrics")
@admin_required
def ai_metrics():
    """Medições de cada chamada ao modelo: `?limit=200&since=<ISO>&format=csv`. Sem texto de perguntas/respostas."""
    try:
        limit = int(request.args.get("limit", 200))
    except ValueError:
        limit = 200
    rows = list_ai_metrics(limit, request.args.get("since") or None)
    if request.args.get("format") == "csv":
        cols = ["created_at", "kind", "status", "model", "total_ms", "ttft_ms", "prompt_tokens",
                "completion_tokens", "tokens_per_sec", "estimated", "calls", "queue_busy", "user_id", "conversation_id"]
        out = [",".join(cols)] + [",".join("" if r[c] is None else str(r[c]).replace(",", ";") for c in cols) for r in rows]
        return Response("\n".join(out) + "\n", mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=ai-metrics.csv"})
    by_model: dict[str, list[dict]] = {}
    for r in rows:
        if r["status"] == "ok":
            by_model.setdefault(r["model"] or "?", []).append(r)
    summary = [{
        "model": k, "requests": len(v),
        "total_ms_avg": _avg([r["total_ms"] for r in v]), "total_ms_median": _median([r["total_ms"] for r in v]),
        "ttft_ms_avg": _avg([r["ttft_ms"] for r in v]),
        "tokens_per_sec_avg": _avg([r["tokens_per_sec"] for r in v]),
        "tokens_per_sec_median": _median([r["tokens_per_sec"] for r in v]),
        "completion_tokens_avg": _avg([r["completion_tokens"] for r in v]),
    } for k, v in sorted(by_model.items())]
    return jsonify({"summary": summary, "errors": sum(1 for r in rows if r["status"] != "ok"), "items": rows})


@bp.get("/api/ai/params")
@admin_required
def ai_params_get():
    return jsonify({"params": ai.ai_params(),
                    "limits": {k: {"default": v[0], "min": v[1], "max": v[2]} for k, v in ai.PARAM_SPECS.items()}})


@bp.patch("/api/ai/params")
@admin_required
def ai_params_patch():
    d = _body()
    clean = {}
    for k, v in d.items():
        spec = ai.PARAM_SPECS.get(k)
        if not spec:
            return jsonify({"error": "invalid_param", "param": k}), 400
        try:
            n = spec[3](v)
        except (TypeError, ValueError):
            return jsonify({"error": "invalid_value", "param": k}), 400
        if not spec[1] <= n <= spec[2]:
            return jsonify({"error": "out_of_range", "param": k, "min": spec[1], "max": spec[2]}), 400
        clean[k] = n
    for k, n in clean.items():
        set_setting(k, str(n))
    return jsonify({"params": ai.ai_params()})
