"""Creation (phase 1): elements, projects, isolation, permission per role and script with a simulated model."""

from __future__ import annotations

import importlib
import json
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
    import shared.creation as creation_mod
    import ai_routes, ask_routes, skill_routes, recipe_routes, create_routes
    import app as web_app_mod
    for m in (db_mod, creation_mod, ai_routes, ask_routes, skill_routes, recipe_routes, create_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    for e, n, r in (("root@x.com", "Root", "admin"), ("ana@x.com", "Ana", "editor"), ("bia@x.com", "Bia", "editor")):
        db_mod.create_user(email=e, name=n, password="secretpassword", role=r)

    def client(email):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
        return c

    def uid(email):
        return next(u["id"] for u in db_mod.list_users() if u["email"] == email)

    return client, uid, create_routes, db_mod


def _open(client):
    assert client("root@x.com").patch("/api/create/access", json={"editors_enabled": True}).status_code == 200


def _element(c, name="Rex", kind="animal", **data):
    r = c.post("/api/create/elements", json={"name": name, "kind": kind, "data": data})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["item"]


def test_editors_blocked_until_admin_allows(env):
    client, *_ = env
    ana = client("ana@x.com")
    assert ana.get("/api/create/meta").get_json()["enabled"] is False
    assert ana.get("/api/create/elements").status_code == 403
    assert ana.patch("/api/create/access", json={"editors_enabled": True}).status_code == 403
    _open(client)
    assert ana.get("/api/create/elements").status_code == 200
    assert ana.get("/create").headers["Location"].endswith("/?tab=criar")      # opens on the main screen
    assert ana.get("/create?embed=1").status_code == 200


def test_element_fields_versions_and_restore(env):
    client, *_ = env
    _open(client)
    ana = client("ana@x.com")
    el = _element(ana, breed="vira-lata", wheels="não é campo de animal")
    assert el["data"] == {"breed": "vira-lata"} and el["version"] == 1
    url = f"/api/create/elements/{el['id']}"
    r = ana.patch(url, json={"data": {"breed": "labrador"}, "version": 1})
    assert r.get_json()["item"]["version"] == 2
    assert ana.patch(url, json={"data": {}, "version": 1}).status_code == 409
    assert ana.post(url + "/restore/1", json={}).get_json()["item"]["data"] == {"breed": "vira-lata"}
    assert [v["version"] for v in ana.get(url + "/versions").get_json()["versions"]] == [3, 2, 1]
    assert ana.post("/api/create/elements", json={"name": "x", "kind": "dragao"}).status_code == 400


def test_isolation_and_sharing(env):
    client, uid, *_ = env
    _open(client)
    ana, bia = client("ana@x.com"), client("bia@x.com")
    el = _element(ana)
    url = f"/api/create/elements/{el['id']}"
    assert bia.get(url).status_code == 404
    assert client("root@x.com").get(url).status_code == 404          # not even the admin
    assert bia.post("/api/create/projects", json={"name": "p", "data": {"element_ids": [el["id"]]}}).status_code == 400
    assert ana.put(url + "/shares", json={"shares": [{"user_id": uid("bia@x.com"), "access": "use"}]}).status_code == 200
    assert bia.get(url).get_json()["item"]["access"] == "use"
    assert bia.patch(url, json={"name": "roubado"}).status_code == 403
    assert bia.delete(url).status_code == 403
    assert bia.post(url + "/duplicate", json={}).status_code == 201


def test_element_in_use_cannot_be_deleted(env):
    client, *_ = env
    _open(client)
    ana = client("ana@x.com")
    el = _element(ana)
    p = ana.post("/api/create/projects", json={"name": "p", "data": {"element_ids": [el["id"]]}}).get_json()["item"]
    r = ana.delete(f"/api/create/elements/{el['id']}")
    assert r.status_code == 409 and r.get_json()["projects"] == 1
    assert ana.delete(f"/api/create/projects/{p['id']}").status_code == 200
    assert ana.delete(f"/api/create/elements/{el['id']}").status_code == 200


def test_script_and_scene_rewrite(env, monkeypatch):
    client, _, routes, db_mod = env
    _open(client)
    ana = client("ana@x.com")
    el = _element(ana, breed="vira-lata caramelo")
    p = ana.post("/api/create/projects", json={"name": "Fuga", "data": {"element_ids": [el["id"]]}}).get_json()["item"]
    url = f"/api/create/projects/{p['id']}"
    assert ana.post(url + "/script", json={}).get_json()["error"] == "plot_required"
    assert ana.patch(url, json={"data": {"plot": "O cão foge de casa."}}).status_code == 200
    assert ana.post(url + "/script", json={}).get_json()["error"] == "no_model"

    pid = db_mod.create_ai_provider("local", "ollama", "http://ollama:11434")
    pid = pid["id"]
    db_mod.add_ai_model(pid, "qwen2.5:7b")
    seen, replies = [], []

    class Msg:
        def __init__(self, text):
            self.choices = [type("C", (), {"message": type("M", (), {"content": text})()})()]

    def fake_chat(provider, model, messages, **kw):
        seen.append(messages)
        return Msg(replies.pop(0))

    monkeypatch.setattr(routes.ai, "chat", fake_chat)
    scene = {"title": "Portão", "action": "Rex sai pelo portão", "elements": ["rex", "Fantasma"], "seconds": 999,
             "dialogue": [{"speaker": "Narrador", "text": "Lá vai ele."}]}
    replies += ["não é json", "```json\n" + json.dumps({"scenes": [scene, scene]}) + "\n```"]
    r = ana.post(url + "/script", json={"count": 2})
    assert r.status_code == 200, r.get_json()
    scenes = r.get_json()["item"]["data"]["scenes"]
    first, second = [s["id"] for s in scenes]
    assert first != second
    assert scenes[0]["elements"] == [el["id"]] and scenes[0]["seconds"] == 120 and not scenes[0]["approved"]
    assert "vira-lata caramelo" in seen[0][1]["content"]

    scenes[0]["approved"] = True
    assert ana.patch(url, json={"data": {"scenes": scenes}}).status_code == 200
    assert ana.post(url + "/script", json={}).get_json()["error"] == "has_approved_scenes"

    replies.append(json.dumps({"scenes": [{**scene, "title": "Rua"}]}))
    r = ana.post(url + f"/scenes/{second}/rewrite", json={"instruction": "na rua"})
    new = r.get_json()["item"]["data"]["scenes"]
    assert [s["title"] for s in new] == ["Portão", "Rua"] and new[0]["approved"] and new[1]["id"] == second

    replies += ["nada", "nada"]
    assert ana.post(url + f"/scenes/{second}/rewrite", json={}).status_code == 422
