"""Recipes (step 6): CRUD, versions, copy, sharing and isolation between users."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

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
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod
    import shared.recipes as rec_mod
    import ai_routes, ask_routes, skill_routes, recipe_routes
    import app as web_app_mod
    for m in (db_mod, rec_mod, ai_routes, ask_routes, skill_routes, recipe_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    for e, n in (("ana@x.com", "Ana"), ("bia@x.com", "Bia"), ("cai@x.com", "Cai")):
        db_mod.create_user(email=e, name=n, password="secretpassword", role="editor")
    return web_app_mod, db_mod, rec_mod


def _client(web_app_mod, email):
    c = web_app_mod.app.test_client()
    assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
    return c


def _uid(db_mod, email):
    return next(u["id"] for u in db_mod.list_users() if u["email"] == email)


BODY = {"name": "Reels 9:16", "description": "Corte curto", "content": {
    "goal": "Gerar um corte vertical de até 30s", "rules": "Sem silêncio no início", "end": "Termina na última frase",
    "bogus": "ignorado"}}


def test_crud_and_versions(env):
    app_, db_mod, _ = env
    ana = _client(app_, "ana@x.com")
    r = ana.post("/api/recipes", json=BODY)
    assert r.status_code == 201
    rec = r.get_json()["recipe"]
    assert rec["version"] == 1 and "bogus" not in rec["content"] and rec["access"] == "owner"
    assert "owner_id" not in rec

    rid = rec["id"]
    # a real edit creates v2; saving the same does not create one
    assert ana.patch(f"/api/recipes/{rid}", json={"content": {"goal": "Novo objetivo"}}).get_json()["recipe"]["version"] == 2
    assert ana.patch(f"/api/recipes/{rid}", json={"content": {"goal": "Novo objetivo"}}).get_json()["recipe"]["version"] == 2
    vs = ana.get(f"/api/recipes/{rid}/versions").get_json()["versions"]
    assert [v["version"] for v in vs] == [2, 1]

    # restoring v1 creates v3 (history preserved)
    back = ana.post(f"/api/recipes/{rid}/restore/1").get_json()["recipe"]
    assert back["version"] == 3 and back["content"]["goal"].startswith("Gerar um corte")
    assert len(ana.get(f"/api/recipes/{rid}/versions").get_json()["versions"]) == 3

    assert ana.delete(f"/api/recipes/{rid}").status_code == 200
    assert ana.get(f"/api/recipes/{rid}").status_code == 404


def test_validation(env):
    app_, _, _ = env
    ana = _client(app_, "ana@x.com")
    assert ana.post("/api/recipes", json={"name": "  "}).status_code == 400
    assert ana.post("/api/recipes", json={"name": "x", "content": {"goal": "a" * 5000}}).get_json()["error"] == "goal_too_long"
    assert ana.post("/api/recipes", json={"name": "x", "content": {"goal": 3}}).status_code == 400
    assert ana.post("/api/recipes", json={"name": "x", "content": "texto"}).status_code == 400


def test_isolation_between_users(env):
    app_, db_mod, _ = env
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    rid = ana.post("/api/recipes", json=BODY).get_json()["recipe"]["id"]
    assert bia.get("/api/recipes").get_json()["recipes"] == []
    # another user gets 404 (not 403) on everything, including the admin
    assert bia.get(f"/api/recipes/{rid}").status_code == 404
    assert bia.patch(f"/api/recipes/{rid}", json={"name": "x"}).status_code == 404
    assert bia.delete(f"/api/recipes/{rid}").status_code == 404
    assert bia.post(f"/api/recipes/{rid}/duplicate").status_code == 404
    assert bia.get(f"/api/recipes/{rid}/versions").status_code == 404
    assert bia.put(f"/api/recipes/{rid}/shares", json={"shares": []}).status_code == 404
    root = _client(app_, "root@x.com")
    assert root.get(f"/api/recipes/{rid}").status_code == 404


def test_share_use_and_edit(env):
    app_, db_mod, _ = env
    ana, bia, cai = (_client(app_, f"{n}@x.com") for n in ("ana", "bia", "cai"))
    rid = ana.post("/api/recipes", json=BODY).get_json()["recipe"]["id"]
    r = ana.put(f"/api/recipes/{rid}/shares", json={"shares": [
        {"user_id": _uid(db_mod, "bia@x.com"), "access": "use"},
        {"user_id": _uid(db_mod, "cai@x.com"), "access": "edit"},
        {"user_id": _uid(db_mod, "ana@x.com"), "access": "edit"},   # the owner is ignored
        {"user_id": 9999, "access": "edit"},                         # a non-existent one is ignored
    ]})
    assert sorted(s["access"] for s in r.get_json()["shares"]) == ["edit", "use"]

    got = bia.get("/api/recipes").get_json()["recipes"]
    assert [x["access"] for x in got] == ["use"] and got[0]["owner_name"] == "Ana"
    # 'use' reads and copies, but does not edit, delete or share
    assert bia.get(f"/api/recipes/{rid}").status_code == 200
    assert bia.patch(f"/api/recipes/{rid}", json={"name": "x"}).status_code == 403
    assert bia.delete(f"/api/recipes/{rid}").status_code == 403
    assert bia.get(f"/api/recipes/{rid}/shares").status_code == 404
    assert bia.put(f"/api/recipes/{rid}/shares", json={"shares": []}).status_code == 404
    # 'edit' edits (new version), but does not delete or share
    assert cai.patch(f"/api/recipes/{rid}", json={"rules": None, "content": {"goal": "Do Cai"}}).get_json()["recipe"]["version"] == 2
    assert cai.delete(f"/api/recipes/{rid}").status_code == 403
    assert cai.put(f"/api/recipes/{rid}/shares", json={"shares": []}).status_code == 404

    # unsharing removes access
    ana.put(f"/api/recipes/{rid}/shares", json={"shares": []})
    assert bia.get(f"/api/recipes/{rid}").status_code == 404


def test_duplicate_is_independent(env):
    app_, db_mod, _ = env
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    rid = ana.post("/api/recipes", json=BODY).get_json()["recipe"]["id"]
    ana.put(f"/api/recipes/{rid}/shares", json={"shares": [{"user_id": _uid(db_mod, "bia@x.com"), "access": "use"}]})
    cp = bia.post(f"/api/recipes/{rid}/duplicate").get_json()["recipe"]
    assert cp["name"] == "Reels 9:16 (cópia)" and cp["version"] == 1 and cp["access"] == "owner"
    assert cp["content"] == ana.get(f"/api/recipes/{rid}").get_json()["recipe"]["content"]
    # the copy is Bia's: Bia edits it without affecting the original, and Ana does not see it
    bia.patch(f"/api/recipes/{cp['id']}", json={"name": "Minha"})
    assert ana.get(f"/api/recipes/{cp['id']}").status_code == 404
    assert ana.get(f"/api/recipes/{rid}").get_json()["recipe"]["name"] == "Reels 9:16"


def test_markdown_export_and_people(env):
    app_, db_mod, rec_mod = env
    ana = _client(app_, "ana@x.com")
    rid = ana.post("/api/recipes", json=BODY).get_json()["recipe"]["id"]
    md = ana.get(f"/api/recipes/{rid}?format=md")
    assert md.mimetype == "text/markdown"
    text = md.get_data(as_text=True)
    assert text.startswith("# Reels 9:16") and "## Objetivo" in text and "## Fim" in text and "## Início" not in text
    assert "Gerar um corte" in rec_mod.to_prompt({"name": "n", "description": "", "content": {"goal": "Gerar um corte"}})
    people = ana.get("/api/recipes/people").get_json()["people"]
    assert "ana@x.com" not in [p["email"] for p in people] and len(people) == 3


def test_auth_required(env):
    app_, _, _ = env
    c = app_.app.test_client()
    assert c.get("/api/recipes").status_code == 401
    assert c.post("/api/recipes", json=BODY).status_code == 401
