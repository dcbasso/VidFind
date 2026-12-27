"""AI providers/models (assistant step 1): database, LiteLLM and routes.

No external services: LiteLLM and the model server are simulated.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.delenv("OLLAMA_CHAT_MODEL", raising=False)

    import shared.db as db_mod
    import shared.ai as ai_mod
    import ai_routes as routes_mod
    import app as web_app_mod

    importlib.reload(db_mod)
    importlib.reload(ai_mod)
    importlib.reload(routes_mod)
    importlib.reload(web_app_mod)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, ai_mod, routes_mod


def _login(client, db_mod, role="admin", email="a@x.com"):
    if not db_mod.has_any_user():
        db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    if email != "root@x.com":
        db_mod.create_user(email=email, name=role, password="secretpassword", role=role)
    r = client.post("/api/auth/login", json={"email": email, "password": "secretpassword"})
    assert r.status_code == 200, r.get_data(as_text=True)


# ── database ─────────────────────────────────────────────────────────────────

def test_models_filtered_by_role_and_default(env):
    _, db, _, _ = env
    db.init_db()
    p = db.create_ai_provider("Ollama", "ollama", "http://ollama:11434/")
    assert p["base_url"] == "http://ollama:11434" and p["kind"] == "local"

    m1 = db.add_ai_model(p["id"], "qwen2.5:7b", roles=["admin", "editor"])
    m2 = db.add_ai_model(p["id"], "qwen2.5:14b", roles=["admin"])
    assert m1["is_default"] is True          # the first one becomes the default
    assert m2["is_default"] is False

    assert [m["model"] for m in db.list_ai_models_for_role("editor")] == ["qwen2.5:7b"]
    assert {m["model"] for m in db.list_ai_models_for_role("admin")} == {"qwen2.5:7b", "qwen2.5:14b"}

    db.update_ai_model(m2["id"], is_default=True)
    admin_models = db.list_ai_models_for_role("admin")
    assert admin_models[0]["model"] == "qwen2.5:14b"          # default first
    assert sum(1 for m in admin_models if m["is_default"]) == 1


def test_disabled_provider_or_model_hidden(env):
    _, db, _, _ = env
    db.init_db()
    p = db.create_ai_provider("P", "ollama", "http://x:1")
    m = db.add_ai_model(p["id"], "m")
    assert len(db.list_ai_models_for_role("editor")) == 1
    db.update_ai_model(m["id"], enabled=False)
    assert db.list_ai_models_for_role("editor") == []
    db.update_ai_model(m["id"], enabled=True)
    db.update_ai_provider(p["id"], enabled=False)
    assert db.list_ai_models_for_role("editor") == []


def test_delete_provider_cascades_models(env):
    _, db, _, _ = env
    db.init_db()
    p = db.create_ai_provider("P", "ollama", "http://x:1")
    m = db.add_ai_model(p["id"], "m")
    assert db.delete_ai_provider(p["id"]) is True
    assert db.get_ai_model(m["id"]) is None


def test_remote_api_types_not_supported_yet(env):
    _, db, _, _ = env
    db.init_db()
    with pytest.raises(ValueError):
        db.create_ai_provider("Claude", "anthropic", "https://api.anthropic.com")


def test_default_provider_seeded_once(env):
    _, db, _, _ = env
    db.init_db()
    db.ensure_default_ai_provider("http://ollama:11434", "qwen2.5:7b")
    db.ensure_default_ai_provider("http://outro:11434", "outro")     # does not duplicate
    provs = db.list_ai_providers()
    assert len(provs) == 1 and provs[0]["models"][0]["model"] == "qwen2.5:7b"
    db.ensure_default_ai_provider("", "")                           # no URL: nothing


# ── LiteLLM ──────────────────────────────────────────────────────────────────

def test_completion_kwargs_per_api_type(env):
    _, _, ai, _ = env
    k = ai.completion_kwargs({"api_type": "ollama", "base_url": "http://o:11434"}, "qwen2.5:7b",
                             [{"role": "user", "content": "oi"}], stream=True)
    assert k["model"] == "ollama_chat/qwen2.5:7b" and k["api_base"] == "http://o:11434" and k["stream"] is True
    assert "api_key" not in k
    k = ai.completion_kwargs({"api_type": "openai_compat", "base_url": "http://lm:1234/v1"}, "llama", [])
    assert k["model"] == "openai/llama" and k["api_key"] == "not-needed"


def test_discover_models(env, monkeypatch):
    _, _, ai, _ = env

    class R:
        def __init__(self, data): self._d = data
        def raise_for_status(self): pass
        def json(self): return self._d

    seen = []
    def fake_get(url, timeout):
        seen.append(url)
        if url.endswith("/api/tags"):
            return R({"models": [{"name": "b"}, {"name": "a"}]})
        return R({"data": [{"id": "z"}, {"id": "y"}]})
    monkeypatch.setattr(ai.requests, "get", fake_get)
    assert ai.discover_models({"api_type": "ollama", "base_url": "http://o:1/"}) == ["a", "b"]
    assert ai.discover_models({"api_type": "openai_compat", "base_url": "http://lm:2/v1"}) == ["y", "z"]
    assert seen == ["http://o:1/api/tags", "http://lm:2/v1/models"]


# ── routes ───────────────────────────────────────────────────────────────────

def test_routes_require_admin_and_filter_for_editor(env):
    web, db, _, _ = env
    admin = web.app.test_client()
    _login(admin, db, "admin", "root@x.com")

    r = admin.post("/api/ai/providers", json={"name": "Ollama", "api_type": "ollama", "base_url": "http://o:11434"})
    assert r.status_code == 201
    pid = r.get_json()["provider"]["id"]
    assert admin.post("/api/ai/providers", json={"name": "ollama", "api_type": "ollama",
                                                 "base_url": "http://o:1"}).status_code == 409
    for bad in ({"name": "", "api_type": "ollama", "base_url": "http://o"},
                {"name": "X", "api_type": "anthropic", "base_url": "http://o"},
                {"name": "X", "api_type": "ollama", "base_url": "ftp://o"}):
        assert admin.post("/api/ai/providers", json=bad).status_code == 400

    r = admin.post(f"/api/ai/providers/{pid}/models", json={"model": "qwen2.5:7b", "roles": ["admin", "editor"]})
    assert r.status_code == 201
    r2 = admin.post(f"/api/ai/providers/{pid}/models", json={"model": "big", "roles": ["admin"]})
    assert r2.status_code == 201
    assert admin.post(f"/api/ai/providers/{pid}/models", json={"model": "big"}).status_code == 409

    editor = web.app.test_client()
    _login(editor, db, "editor", "ed@x.com")
    assert [m["model"] for m in editor.get("/api/ai/models").get_json()["models"]] == ["qwen2.5:7b"]
    assert editor.get("/api/ai/providers").status_code == 403
    assert editor.post("/api/ai/providers", json={}).status_code == 403
    assert web.app.test_client().get("/api/ai/models").status_code == 401


def test_discover_and_test_endpoints(env, monkeypatch):
    web, db, ai, routes = env
    c = web.app.test_client()
    _login(c, db, "admin", "root@x.com")
    pid = c.post("/api/ai/providers", json={"name": "O", "api_type": "ollama",
                                            "base_url": "http://o:11434"}).get_json()["provider"]["id"]
    mid = c.post(f"/api/ai/providers/{pid}/models", json={"model": "m"}).get_json()["model"]["id"]

    monkeypatch.setattr(routes.ai, "discover_models", lambda prov: ["m", "n"])
    assert c.post(f"/api/ai/providers/{pid}/discover").get_json() == {"models": ["m", "n"]}

    def boom(prov): raise ConnectionError("recusou")
    monkeypatch.setattr(routes.ai, "discover_models", boom)
    r = c.post(f"/api/ai/providers/{pid}/discover")
    assert r.status_code == 502 and r.get_json()["error"] == "unreachable"

    fake = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=" ok "))])
    monkeypatch.setattr(routes.ai, "chat", lambda *a, **k: fake)
    r = c.post(f"/api/ai/models/{mid}/test")
    assert r.status_code == 200 and r.get_json()["reply"] == "ok"

    def fail(*a, **k): raise RuntimeError("modelo não encontrado")
    monkeypatch.setattr(routes.ai, "chat", fail)
    r = c.post(f"/api/ai/models/{mid}/test")
    assert r.status_code == 502 and r.get_json()["ok"] is False
    assert c.post("/api/ai/models/9999/test").status_code == 404
