"""Tags: anyone creates and tags; only the admin deletes from the registry."""

from __future__ import annotations

from test_recipes import _client, env  # noqa: F401  (same app and user setup)


def test_tags_are_shared_and_only_admin_deletes(env, tmp_path):
    web, db, _ = env
    path = str(tmp_path / "a.mp4")
    db.upsert_video(raw_path=path, folder="RAW", name="a")
    ana, bia, admin = (_client(web, f"{n}@x.com") for n in ("ana", "bia", "root"))
    q = {"video_path": path}

    assert ana.post("/api/video/tags", json={"video_path": path, "name": "  Entrevista  Longa "}).status_code == 200
    r = bia.post("/api/video/tags", json={"video_path": path, "name": "entrevista longa"}).get_json()
    [tag] = r["tags"]
    assert tag["name"] == "Entrevista Longa"                       # same tag, without duplicating
    assert bia.get("/api/tags").get_json()["tags"] == [{"id": tag["id"], "name": tag["name"], "videos": 1}]
    for bad in ("", "a,b", "x" * 41):
        assert ana.post("/api/video/tags", json={"video_path": path, "name": bad}).status_code == 400, bad
    assert ana.post("/api/video/tags", json={"video_path": "/nada.mp4", "name": "x"}).status_code == 404
    listed = [v for v in ana.get("/api/videos").get_json() if v["video_path"] == path]
    assert listed[0]["tags"] == ["Entrevista Longa"]

    assert bia.delete("/api/video/tags", query_string={**q, "tag_id": tag["id"]}).get_json() == {"tags": []}
    assert ana.get("/api/tags").get_json()["tags"][0]["videos"] == 0   # untagging does not delete the tag
    ana.post("/api/video/tags", json={"video_path": path, "name": "Entrevista Longa"})
    assert ana.delete(f"/api/tags/{tag['id']}").status_code == 403
    assert admin.delete(f"/api/tags/{tag['id']}").status_code == 200
    assert ana.get("/api/video/tags", query_string=q).get_json() == {"tags": []}
    assert admin.delete(f"/api/tags/{tag['id']}").status_code == 404


def test_deleting_a_video_drops_its_tag_links(env, tmp_path):
    _, db, _ = env
    from shared import tags
    v = db.upsert_video(raw_path=str(tmp_path / "a.mp4"), folder="RAW", name="a")
    tags.attach(v["id"], "x", None)
    conn = db.get_db()
    conn.execute("DELETE FROM videos WHERE id = ?", (v["id"],))
    conn.close()
    assert tags.list_tags()[0]["videos"] == 0
