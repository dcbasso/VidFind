"""Thumbnails (automatic and custom) and collection change."""
from __future__ import annotations

import io
import subprocess

from test_recipes import _client, env  # noqa: F401


def _video(db, tmp_path, name="a"):
    path = tmp_path / f"{name}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=3", "-pix_fmt", "yuv420p", str(path)], check=True)
    return db.upsert_video(raw_path=str(path), folder="RAW", name=name, duration=3.0)


def test_thumbnail_is_automatic_and_can_be_replaced(env, tmp_path, monkeypatch):
    web, db, _ = env
    monkeypatch.setenv("THUMBS_PATH", str(tmp_path / "thumbs"))
    v = _video(db, tmp_path)
    ana, q = _client(web, "ana@x.com"), {"video_path": v["play_path"]}
    get = lambda: ana.get("/api/video/thumbnail", query_string=q)
    r = get()
    assert r.status_code == 200 and r.headers["X-Thumbnail"] == "auto" and r.data[:2] == b"\xff\xd8"

    assert ana.post("/api/video/thumbnail", json={**q, "time": 1.0}).status_code == 200
    assert get().headers["X-Thumbnail"] == "custom"
    bad = {**q, "file": (io.BytesIO(b"#EXTM3U\nhttp://evil/x.ts"), "x.jpg")}
    assert ana.post("/api/video/thumbnail", data=bad, content_type="multipart/form-data").status_code == 400
    ok = {**q, "file": (io.BytesIO(r.data), "t.jpg")}
    assert ana.post("/api/video/thumbnail", data=ok, content_type="multipart/form-data").status_code == 200
    assert ana.post("/api/video/thumbnail", json={**q, "time": 99}).status_code == 400
    assert ana.delete("/api/video/thumbnail", query_string=q).status_code == 200
    assert get().headers["X-Thumbnail"] == "auto"


def test_move_changes_catalog_and_index_but_not_files(env, tmp_path, monkeypatch):
    web, db, _ = env
    import video_routes
    from shared import collections_registry as collections
    calls = []
    monkeypatch.setattr(video_routes, "_reindex", lambda paths, folder: calls.append((paths, folder)))
    v = _video(db, tmp_path)
    ana = _client(web, "ana@x.com")
    cid = ana.post("/api/collections", json={"name": "Shows"}).get_json()["collection"]["id"]
    body = {"video_paths": [v["play_path"]], "collection_id": cid}
    assert ana.post("/api/videos/move", json=body).get_json() == {"moved": 1, "folder": "RAW/Shows"}
    moved = db.get_video_by_path(v["play_path"])
    assert moved["folder"] == "RAW/Shows" and moved["raw_path"] == v["raw_path"] and calls[0][1] == "RAW/Shows"
    assert next(c for c in collections.list_collections() if c["id"] == cid)["videos"] == 1

    db.create_job(video_id=v["id"], created_by=None, options={})
    conn = db.get_db()
    conn.execute("UPDATE jobs SET status = 'running'")
    conn.commit()
    conn.close()
    assert ana.post("/api/videos/move", json=body).status_code == 409
    assert ana.post("/api/videos/move", json={**body, "collection_id": 999}).status_code == 404
