"""User profile, debug mode (technical footer), AI parameters and metrics in admin."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
from test_ask import SNIPS, _chunks, _events, _login, _setup_model  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL", "OLLAMA_NUM_CTX"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod, shared.ai as ai_mod, shared.rag as rag_mod
    import ai_routes, ask_routes, profile_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, ai_routes, ask_routes, profile_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, ask_routes


def _ask(c, routes, monkeypatch, m, **extra):
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: (k["trace"].append(
        {"query": "gato", "mode": "keyword", "hits": 2, "new": 2, "ms": 3}), SNIPS)[1])
    monkeypatch.setattr(routes.ai, "chat", lambda *a, **k: iter(_chunks("O gato ", "subiu [1]")))
    return _events(c.post("/api/ask", json={"question": "o que o gato fez?", "model_id": m["id"], **extra}))


def test_debug_is_per_user_and_off_by_default(env, monkeypatch):
    app_mod, db, routes = env
    m = _setup_model(db)
    c = app_mod.app.test_client()
    _login(c, db, "ed@x.com", "editor")
    assert c.get("/api/me/prefs").get_json()["prefs"] == {"debug": False, "assistant": True, "theme": None, "lang": None,
                                                           "sort_todos": None, "sort_videos": None, "sort_audios": None, "sort_imagens": None}
    done = _ask(c, routes, monkeypatch, m)[-1][1]
    assert done["debug"] is None and done["metrics"]["total_ms"] >= 0      # without debug nothing technical leaks

    assert c.patch("/api/me/prefs", json={"debug": True}).get_json()["prefs"]["debug"] is True
    done = _ask(c, routes, monkeypatch, m)[-1][1]
    g = done["debug"]
    assert g["model"] == "qwen2.5:7b" and g["snippets"] == 2 and g["queries"][0]["query"] == "gato"
    assert g["num_ctx"] == 8192 and g["cited"] == 1

    other = app_mod.app.test_client()
    _login(other, db, "ed2@x.com", "editor")
    assert other.get("/api/me/prefs").get_json()["prefs"]["debug"] is False   # the preference belongs to each account


def test_prefs_reject_unknown_and_non_bool(env):
    app_mod, db, _ = env
    c = app_mod.app.test_client()
    _login(c, db, "ed@x.com", "editor")
    assert c.patch("/api/me/prefs", json={"debug": "yes"}).status_code == 400
    assert c.patch("/api/me/prefs", json={"admin": True}).status_code == 400


def test_profile_name_and_password(env):
    app_mod, db, _ = env
    c = app_mod.app.test_client()
    _login(c, db, "ed@x.com", "editor")
    assert c.get("/profile").status_code == 200
    assert c.patch("/api/me/profile", json={"name": "Nova"}).get_json()["user"]["name"] == "Nova"
    assert c.patch("/api/me/profile", json={"name": "  "}).status_code == 400
    bad = c.patch("/api/me/profile", json={"current_password": "errada", "new_password": "abcdef"})
    assert bad.status_code == 403
    assert c.patch("/api/me/profile", json={"current_password": "secretpassword", "new_password": "abc"}).status_code == 400
    assert c.patch("/api/me/profile", json={"current_password": "secretpassword", "new_password": "novasenha1"}).status_code == 200
    c.post("/api/auth/logout")
    assert c.post("/api/auth/login", json={"email": "ed@x.com", "password": "novasenha1"}).status_code == 200


def test_api_key_cannot_change_profile(env):
    app_mod, db, _ = env
    c = app_mod.app.test_client()
    _login(c, db, "ed@x.com", "editor")
    with db.get_db() as conn:
        uid = conn.execute("SELECT id FROM users WHERE email = 'ed@x.com'").fetchone()["id"]
    token = db.create_api_key(uid, "k", scopes="read,write")["key"]
    r = app_mod.app.test_client().patch("/api/me/profile", json={"name": "X"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_params_admin_only_validated_and_applied(env):
    app_mod, db, _ = env
    ed = app_mod.app.test_client(); _login(ed, db, "ed@x.com", "editor")
    assert ed.get("/api/ai/params").status_code == 403
    adm = app_mod.app.test_client(); _login(adm, db, "root@x.com", "admin")
    assert adm.get("/api/ai/params").get_json()["params"]["ai_num_ctx"] == 8192
    assert adm.patch("/api/ai/params", json={"ai_num_ctx": 100}).status_code == 400
    assert adm.patch("/api/ai/params", json={"ai_foo": 1}).status_code == 400
    assert adm.patch("/api/ai/params", json={"ai_num_ctx": "16384", "ai_temperature_ask": 0.5}).status_code == 200
    from shared import ai
    p = {"api_type": "ollama", "base_url": "http://x"}
    assert ai.completion_kwargs(p, "m", [])["num_ctx"] == 16384
    assert ai.ai_params()["ai_temperature_ask"] == 0.5


def test_metrics_endpoint_summary_and_csv(env):
    app_mod, db, _ = env
    for tps in (10.0, 30.0):
        db.add_ai_metric({"kind": "ask", "status": "ok", "model": "qwen", "total_ms": 2000, "ttft_ms": 500,
                          "completion_tokens": 50, "tokens_per_sec": tps})
    adm = app_mod.app.test_client(); _login(adm, db, "root@x.com", "admin")
    d = adm.get("/api/ai/metrics").get_json()
    s = d["summary"][0]
    assert s["requests"] == 2 and s["tokens_per_sec_avg"] == 20.0 and s["completion_tokens_avg"] == 50.0
    csv = adm.get("/api/ai/metrics?format=csv")
    assert csv.mimetype == "text/csv" and "qwen" in csv.get_data(as_text=True)
    assert adm.get("/api/ai/metrics?since=2999-01-01T00:00:00Z").get_json()["items"] == []


def test_theme_and_language_are_saved_in_the_account(env):
    # theme and language follow the account; a value outside the list is refused
    app_mod, db, _ = env
    c = app_mod.app.test_client()
    _login(c, db, "ed@x.com", "editor")
    r = c.patch("/api/me/prefs", json={"theme": "papel", "lang": "es"})
    assert r.get_json()["prefs"]["theme"] == "papel"
    assert c.get("/api/me/prefs").get_json()["prefs"]["lang"] == "es"
    for bad in ({"theme": "neon"}, {"lang": "fr"}, {"theme": True}, {"debug": "papel"}):
        assert c.patch("/api/me/prefs", json=bad).status_code == 400
