"""Custom fields: definition (admin), values per video, search, Library and AI suggestion."""

from __future__ import annotations

from shared import fields
from test_recipes import _client, env  # noqa: F401  (same app and user setup)


def _video(db, tmp_path, name="a", folder="RAW"):
    return db.upsert_video(raw_path=str(tmp_path / f"{name}.mp4"), folder=folder, name=name)


def _field(admin, name, kind="text", **extra):
    r = admin.post("/api/fields", json={"name": name, "type": kind, **extra})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["field"]


def test_only_admin_defines_and_names_do_not_clash(env, tmp_path):
    web, db, _ = env
    ana, admin = _client(web, "ana@x.com"), _client(web, "root@x.com")
    assert ana.post("/api/fields", json={"name": "Cliente", "type": "text"}).status_code == 403
    field = _field(admin, "Cliente")
    assert admin.post("/api/fields", json={"name": "cliente", "type": "text"}).status_code == 409
    assert admin.post("/api/fields", json={"name": "Status", "type": "choice", "options": []}).status_code == 400
    assert admin.post("/api/fields", json={"name": "X", "type": "arquivo"}).status_code == 400
    assert admin.post("/api/fields", json={"name": "X", "type": "text", "collection_id": 999}).status_code == 400
    assert ana.patch(f"/api/fields/{field['id']}", json={"name": "Y"}).status_code == 403
    assert ana.delete(f"/api/fields/{field['id']}").status_code == 403


def test_values_are_typed_filtered_searched_and_deleted(env, tmp_path):
    web, db, _ = env
    ana, admin = _client(web, "ana@x.com"), _client(web, "root@x.com")
    path = _video(db, tmp_path)["play_path"]
    text = _field(admin, "Cliente")
    choice = _field(admin, "Formato", "choice", options=["Entrevista", "Aula", "aula"])
    number = _field(admin, "Episódio", "number")
    when = _field(admin, "Gravado em", "date")
    flag = _field(admin, "Autorizado", "boolean")
    assert choice["options"] == ["Entrevista", "Aula"]

    url = "/api/video/fields"
    values = {text["id"]: "Prefeitura de Lages", choice["id"]: "aula", number["id"]: "3,0",
              when["id"]: "2026-03-01", flag["id"]: True}
    r = ana.put(url, json={"video_path": path, "values": values, "from_ai": [text["id"]]})
    assert r.status_code == 200, r.get_json()
    saved = {f["name"]: f for f in r.get_json()["fields"]}
    assert saved["Formato"]["value"] == "Aula" and saved["Episódio"]["value"] == "3"
    assert saved["Autorizado"]["value"] == "yes"
    assert saved["Cliente"]["source"] == "ai" and saved["Formato"]["source"] == "user"

    for bad in ({number["id"]: "três"}, {when["id"]: "01/03/2026"}, {choice["id"]: "Filme"}, {flag["id"]: "talvez"}):
        assert ana.put(url, json={"video_path": path, "values": {text["id"]: "outro", **bad}}).status_code == 400, bad
    assert fields.for_video(db.get_video_by_path(path))[0]["value"] == "Prefeitura de Lages"    # all or nothing

    lib = ana.get("/api/library?q=lages").get_json()
    assert lib["total"] == 1 and lib["facets"]["field"] == {f"{choice['id']}:Aula": 1, f"{flag['id']}:yes": 1}
    assert ana.get(f"/api/library?field={choice['id']}:Entrevista").get_json()["total"] == 0
    [hit] = ana.get("/api/fields/search?q=prefeitura").get_json()["results"]
    assert hit["fields"] == [{"name": "Cliente", "value": "Prefeitura de Lages"}]
    assert ana.get("/api/fields/search?q=prefeitura&folder=Outra").get_json()["results"] == []

    ana.put(url, json={"video_path": path, "values": {text["id"]: ""}})
    assert ana.get("/api/fields/search?q=prefeitura").get_json()["results"] == []
    admin.delete(f"/api/fields/{choice['id']}")
    assert db.get_db().execute("SELECT COUNT(*) FROM video_field_values WHERE field_id = ?",
                               (choice["id"],)).fetchone()[0] == 0


def test_field_of_a_collection_only_shows_there(env, tmp_path):
    web, db, _ = env
    admin = _client(web, "root@x.com")
    inside = _video(db, tmp_path, "a", "RAW/Cursos")["play_path"]
    outside = _video(db, tmp_path, "b")["play_path"]
    cid = next(c["id"] for c in admin.get("/api/collections").get_json()["collections"] if c["folder"] == "Cursos")
    field = _field(admin, "Professor", collection_id=cid)
    assert [f["name"] for f in admin.get(f"/api/video/fields?video_path={inside}").get_json()["fields"]] == ["Professor"]
    assert admin.get(f"/api/video/fields?video_path={outside}").get_json()["fields"] == []
    r = admin.put("/api/video/fields", json={"video_path": outside, "values": {field["id"]: "x"}})
    assert r.status_code == 404


def test_suggestions_keep_only_what_fits(env, tmp_path):
    targets = [{"id": 1, "type": "choice", "options": ["Aula"]}, {"id": 2, "type": "number", "options": []},
               {"id": 3, "type": "text", "options": []}]
    reply = '```json\n{"values": {"1": "aula", "2": "muitos", "3": null, "9": "x"}}\n```'
    assert fields.parse(reply, targets) == {"1": "Aula"}


def test_suggest_needs_fields_and_saves_nothing(env, tmp_path, monkeypatch):
    web, db, _ = env
    admin = _client(web, "root@x.com")
    path = _video(db, tmp_path)["play_path"]
    r = admin.post("/api/video/fields/suggest", json={"video_path": path})
    assert r.status_code == 409 and r.get_json()["error"] == "no_fields"


def test_suggestion_accepts_keys_copied_from_the_field_list():
    from shared import fields
    targets = [{"id": 1, "name": "Client", "type": "text", "options": []}]
    assert fields.parse('{"values": {"id 1": "Acme"}}', targets) == {"1": "Acme"}
    assert '{"values": {"1": value}}' in fields.messages("v", targets, "", "")[0]["content"]
