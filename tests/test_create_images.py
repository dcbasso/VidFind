"""Criação (fase 2): fila de imagens, aprovação, referências nas cenas, acesso e worker com ComfyUI simulado."""

from __future__ import annotations

import importlib
import io
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL", "IMAGEGEN_URL", "CREATE_PATH"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod
    import shared.imagegen as gen_mod
    import ai_routes, ask_routes, skill_routes, recipe_routes, create_routes, create_image_routes
    import app as web_app_mod
    for m in (db_mod, gen_mod, ai_routes, ask_routes, skill_routes, recipe_routes, create_routes,
              create_image_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    for e, n, r in (("root@x.com", "Root", "admin"), ("ana@x.com", "Ana", "editor")):
        db_mod.create_user(email=e, name=n, password="secretpassword", role=r)
    db_mod.set_setting("create_editors", "1")

    def client(email):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
        return c

    def ready():
        monkeypatch.setattr(create_image_routes, "_engines", lambda: [
            {"id": "flux2_klein_4b", "state": "ready", "needs_reference": False},
            {"id": "qwen_edit_2511", "state": "ready", "needs_reference": True}])

    return client, db_mod, gen_mod, ready


def _element(c, name="Rex"):
    return c.post("/api/create/elements", json={"name": name, "kind": "animal",
                                                "data": {"breed": "caramelo"}}).get_json()["item"]


def _upload(c, item_id):
    r = c.post(f"/api/create/elements/{item_id}/images/upload", data={"file": (io.BytesIO(PNG), "x.png")})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["images"][0]


def test_without_service_generation_is_explained(env):
    client, *_ = env
    ana = client("ana@x.com")
    el = _element(ana)
    states = {e["state"] for e in ana.get("/api/create/images/engines").get_json()["engines"]}
    assert states == {"not_installed"}
    r = ana.post(f"/api/create/elements/{el['id']}/images", json={"target": "candidate"})
    assert r.status_code == 409 and r.get_json()["error"] == "not_installed"


def test_candidates_approval_sheet_and_scene_references(env):
    client, db_mod, _, ready = env
    ready()
    ana = client("ana@x.com")
    el = _element(ana)
    url = f"/api/create/elements/{el['id']}/images"
    assert ana.post(url, json={"target": "sheet"}).get_json()["error"] == "reference_not_approved"
    r = ana.post(url, json={"target": "candidate", "count": 9})
    assert r.status_code == 202 and len(r.get_json()["images"]) == 4
    assert ana.post(url, json={"target": "candidate", "engine": "qwen_edit_2511"}).get_json()["error"] == "reference_required"

    first, second = _upload(ana, el["id"]), _upload(ana, el["id"])
    for img in (first, second):
        assert ana.post(f"/api/create/images/{img['id']}/approve", json={}).status_code == 200
    images = {i["id"]: i for i in ana.get(url).get_json()["images"]}
    assert images[second["id"]]["approved"] and not images[first["id"]]["approved"]

    adjusted = ana.post(url, json={"target": "candidate", "source_id": second["id"], "instruction": "coleira azul"})
    assert adjusted.get_json()["images"][0]["refs"] == [second["id"]]
    sheet = ana.post(url, json={"target": "sheet"}).get_json()["images"]
    assert len(sheet) == 5 and all(i["refs"] == [second["id"]] for i in sheet)

    p = ana.post("/api/create/projects", json={"name": "p", "data": {
        "format": "9:16", "element_ids": [el["id"]],
        "scenes": [{"title": "t", "action": "corre", "elements": [el["id"]]}]}}).get_json()["item"]
    sid = p["data"]["scenes"][0]["id"]
    r = ana.post(f"/api/create/projects/{p['id']}/images", json={"target": "scene", "scene_id": sid})
    img = r.get_json()["images"][0]
    assert img["refs"] == [second["id"]] and (img["width"], img["height"]) == (768, 1344)
    assert "Rex" in db_mod.get_create_image(img["id"])["prompt"]


def test_images_are_private_and_files_follow_the_item(env):
    client, _, gen_mod, _ = env
    ana, root = client("ana@x.com"), client("root@x.com")
    el = _element(ana)
    img = _upload(ana, el["id"])
    assert ana.get(f"/api/create/images/{img['id']}/file").data == PNG
    assert root.get(f"/api/create/images/{img['id']}/file").status_code == 404
    assert root.delete(f"/api/create/images/{img['id']}").status_code == 404
    bad = ana.post(f"/api/create/elements/{el['id']}/images/upload", data={"file": (io.BytesIO(b"<svg/>"), "x.png")})
    assert bad.get_json()["error"] == "file_invalid"
    folder = gen_mod.folder(el["id"])
    assert folder.is_dir()
    assert ana.delete(f"/api/create/elements/{el['id']}").status_code == 200
    assert not folder.exists()


def test_worker_generates_and_records_failure(env, monkeypatch):
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    el = _element(ana)
    ana.post(f"/api/create/elements/{el['id']}/images", json={"target": "candidate", "count": 2})
    monkeypatch.setenv("IMAGEGEN_URL", "http://imagegen:8188")
    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    importlib.reload(indexer)
    monkeypatch.setattr(indexer.imagegen, "unload_ollama", lambda: None)
    monkeypatch.setattr(indexer.imagegen, "translate", lambda p: "EN " + p)
    results = [PNG, gen_mod.ImageError("model_failed: OOM")]

    def fake(*args, **kwargs):
        out = results.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(indexer.imagegen, "generate", fake)
    assert indexer.run_next_image() and indexer.run_next_image() and not indexer.run_next_image()
    images = sorted(db_mod.list_create_images(el["id"]), key=lambda i: i["id"])
    assert [i["status"] for i in images] == ["done", "failed"]
    assert images[0]["file"] and images[0]["prompt"].startswith("EN ") and "OOM" in images[1]["error"]


def test_workflows_reference_their_inputs(env):
    gen_mod = env[2]
    for engine in gen_mod.ENGINES:
        graph = gen_mod.workflow(engine, "p", ["a.png", "b.png"], 1024, 1024, 7)
        for node in graph.values():
            for value in node["inputs"].values():
                if isinstance(value, list):
                    assert value[0] in graph, (engine, value)
