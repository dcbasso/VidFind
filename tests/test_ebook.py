"""Ebook (phase 3): outline, chapters, permission per role and export to PDF, EPUB and HTML."""

from __future__ import annotations

import importlib
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.dom import minidom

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
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL", "IMAGEGEN_URL", "CREATE_PATH"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod
    import shared.imagegen as gen_mod
    import ai_routes, ask_routes, skill_routes, recipe_routes, create_routes, create_image_routes, create_book_routes
    import app as web_app_mod
    for m in (db_mod, gen_mod, ai_routes, ask_routes, skill_routes, recipe_routes, create_routes,
              create_image_routes, create_book_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    for e, n, r in (("root@x.com", "Root", "admin"), ("ana@x.com", "Ana", "editor")):
        db_mod.create_user(email=e, name=n, password="secretpassword", role=r)
    db_mod.set_setting("create_editors", "1")

    def client(email):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
        return c

    return client, db_mod, gen_mod, create_book_routes, create_image_routes, monkeypatch


class Msg:
    def __init__(self, text):
        self.choices = [type("C", (), {"message": type("M", (), {"content": text})()})()]


def _project(c, db_mod):
    el = c.post("/api/create/elements", json={"name": "Rex", "kind": "animal", "data": {}}).get_json()["item"]
    p = c.post("/api/create/projects", json={"name": "A fuga & <o cão>", "data": {
        "output": "ebook", "plot": "Um cão foge.", "element_ids": [el["id"]]}}).get_json()["item"]
    provider = db_mod.create_ai_provider("local", "ollama", "http://ollama:11434")
    db_mod.add_ai_model(provider["id"], "qwen2.5:7b")
    return el, p


TEXT = "Rex olhou o portão aberto e pensou no mundo lá fora, cheio de cheiros novos & convidativos <agora>."


def test_outline_chapter_and_exports(env):
    client, db_mod, gen_mod, routes, image_routes, monkeypatch = env
    ana = client("ana@x.com")
    el, p = _project(ana, db_mod)
    url = f"/api/create/projects/{p['id']}"
    replies = [json.dumps({"chapters": [{"title": "O portão", "summary": "Rex sai.", "elements": ["rex", "Outro"]},
                                        {"title": "A rua", "summary": "Rex anda."}]}),
               f"**O portão**\n{TEXT}\n\n{TEXT}\nRESUMO: Rex saiu de casa."]
    seen = []

    def fake(provider, model, messages, **kw):
        seen.append(messages)
        return Msg(replies.pop(0))

    monkeypatch.setattr(routes.ai, "chat", fake)
    assert ana.get(url + "/book/export/pdf").get_json()["error"] == "no_chapters"
    r = ana.post(url + "/book/outline", json={"count": 2})
    assert r.status_code == 200, r.get_json()
    chapters = r.get_json()["item"]["data"]["book"]["chapters"]
    assert [c["title"] for c in chapters] == ["O portão", "A rua"] and chapters[0]["elements"] == [el["id"]]
    cid = chapters[0]["id"]
    chapter = ana.post(url + f"/book/chapters/{cid}/write", json={}).get_json()["item"]["data"]["book"]["chapters"][0]
    assert chapter["summary"] == "Rex saiu de casa." and chapter["text"].startswith("Rex olhou")
    assert "RESUMO" not in chapter["text"]
    assert ana.post(url + "/book/outline", json={}).get_json()["error"] == "has_chapters"

    # the approved cover and chapter illustrations go into the book
    monkeypatch.setattr(image_routes, "_engines", lambda: [
        {"id": "flux2_klein_4b", "state": "ready", "needs_reference": False}])
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(png, "PNG")
    for key in ("cover", cid):
        img = ana.post(url + "/images", json={"target": "scene", "scene_id": key}).get_json()["images"][0]
        folder = gen_mod.folder(p["id"])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{img['id']}.png").write_bytes(png.getvalue())
        db_mod.finish_create_image(img["id"], file=f"{img['id']}.png")
        ana.post(f"/api/create/images/{img['id']}/approve", json={})

    pdf = ana.get(url + "/book/export/pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    page = ana.get(url + "/book/export/html").data.decode()
    assert "&lt;agora&gt;" in page and page.count("data:image/jpeg") == 2 and "FLUX.2 Klein 4B" in page
    z = zipfile.ZipFile(io.BytesIO(ana.get(url + "/book/export/epub").data))
    assert z.namelist()[0] == "mimetype" and z.read("mimetype") == b"application/epub+zip"
    for name in z.namelist():
        if name.endswith((".xhtml", ".opf", ".xml")):
            minidom.parseString(z.read(name))          # well-formed XML
    assert {"OEBPS/cover.jpg", "OEBPS/img1.jpg", "OEBPS/c1.xhtml", "OEBPS/nav.xhtml"} <= set(z.namelist())


@pytest.mark.parametrize("tail", ["\nRESUMO: fim.", " RESUMO: fim.", "\n**Resumo:** fim.", " SUMARY: fim."])
def test_summary_marker_never_leaks_into_the_text(tail):
    from shared.ebook import parse_chapter
    text, summary = parse_chapter(TEXT + tail)
    assert text == TEXT and summary == "fim."


def test_admin_controls_editors_and_formats(env):
    client, db_mod, *_ = env
    ana, root = client("ana@x.com"), client("root@x.com")
    _, p = _project(ana, db_mod)
    url = f"/api/create/projects/{p['id']}/book"
    assert ana.patch("/api/create/ebook", json={"editors": False}).status_code == 403
    assert root.patch("/api/create/ebook", json={"formats": ["pdf"]}).get_json()["formats"] == ["pdf"]
    assert ana.get(url + "/export/epub").get_json()["error"] == "format_disabled"
    root.patch("/api/create/ebook", json={"editors": False})
    assert ana.get(url + "/export/pdf").get_json()["error"] == "ebook_disabled"
    assert root.get(url + "/export/pdf").status_code == 404        # someone else's project
