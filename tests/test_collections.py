"""Coleções: cadastro, pastas antigas, renomear sem mover, permissões e filtro de busca."""

from __future__ import annotations

from test_recipes import _client, env  # noqa: F401  (mesma montagem de app e usuários)


def test_key_and_filter(env):
    import shared.collections_registry as col
    assert col.key_of("RAW/Eventos/2026") == "Eventos/2026"
    assert col.key_of("720p/Aulas") == col.key_of("Aulas") == "Aulas"
    assert col.key_of("RAW") == col.key_of(".") == col.key_of("") == ""
    assert '"RAW/Aulas"' in col.meili_filter("Aulas") and col.meili_filter("Aulas").startswith("folder IN [")
    assert '\\"' in col.meili_filter('a"b')


def test_videos_create_collections_and_rename_keeps_folder(env, tmp_path):
    web, db, _ = env
    db.upsert_video(raw_path=str(tmp_path / "a.mp4"), folder="RAW/Aulas", name="a")
    db.upsert_video(raw_path=str(tmp_path / "b.mp4"), folder="720p/Aulas", name="b")
    admin = _client(web, "root@x.com")
    [c] = admin.get("/api/collections").get_json()["collections"]
    assert (c["folder"], c["name"], c["videos"]) == ("Aulas", "Aulas", 2)

    r = admin.patch(f"/api/collections/{c['id']}", json={"name": "Aulas de 2026", "description": "Turma A"})
    assert r.get_json()["collection"]["folder"] == "Aulas"
    db.init_db()  # nova partida não recria pelo nome antigo
    assert [x["name"] for x in admin.get("/api/collections").get_json()["collections"]] == ["Aulas de 2026"]

    import shared.collections_registry as col
    assert col.resolve("aulas de 2026") == "Aulas"
    assert admin.delete(f"/api/collections/{c['id']}").status_code == 409


def test_create_validation_and_permissions(env):
    web, _, _ = env
    ana, bia, admin = (_client(web, f"{n}@x.com") for n in ("ana", "bia", "root"))
    made = ana.post("/api/collections", json={"name": "Clientes/Acme"}).get_json()["collection"]
    assert made["folder"] == "Clientes/Acme" and made["can_edit"]
    assert bia.post("/api/collections", json={"name": "clientes/acme"}).status_code == 409
    for bad in ("", "RAW", "720p/x", ".oculta", "_inbox", "../.."):
        assert bia.post("/api/collections", json={"name": bad}).status_code == 400, bad
    assert bia.patch(f"/api/collections/{made['id']}", json={"name": "x"}).status_code == 403
    assert bia.delete(f"/api/collections/{made['id']}").status_code == 403
    assert admin.delete(f"/api/collections/{made['id']}").status_code == 200
    assert ana.get("/api/collections").get_json()["collections"] == []
