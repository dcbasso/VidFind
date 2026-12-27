"""Comments at a video instant and review status."""

from __future__ import annotations

from test_recipes import _client, env  # noqa: F401  (same app and user setup)


def _video(db, tmp_path, name="a"):
    path = str(tmp_path / f"{name}.mp4")
    return db.upsert_video(raw_path=path, folder="RAW", name=name)


def test_comment_reply_resolve_and_delete(env, tmp_path):
    web, db, _ = env
    path = _video(db, tmp_path)["play_path"]
    ana, bia, admin = (_client(web, f"{n}@x.com") for n in ("ana", "bia", "root"))
    url = "/api/video/comments"

    assert ana.post(url, json={"video_path": path, "body": "  geral  "}).status_code == 201
    r = ana.post(url, json={"video_path": path, "body": "cortar aqui", "time": 12.5}).get_json()
    assert [c["body"] for c in r["comments"]] == ["cortar aqui", "geral"]        # general ones at the end
    first = r["comments"][0]
    assert first["can_delete"] and first["time"] == 12.5 and r["open"] == 2

    r = bia.post(url, json={"video_path": path, "body": "feito", "parent_id": first["id"], "time": 99}).get_json()
    [reply] = r["comments"][0]["replies"]
    assert reply["time"] is None
    r = ana.post(url, json={"video_path": path, "body": "ok", "parent_id": reply["id"]}).get_json()
    assert len(r["comments"][0]["replies"]) == 2 and len(r["comments"]) == 2       # one level only

    assert bia.patch(f"{url}/{reply['id']}", json={"resolved": True}).status_code == 400
    r = bia.patch(f"{url}/{first['id']}", json={"resolved": True}).get_json()
    assert r["open"] == 1 and r["comments"][0]["resolved_by"]
    assert bia.patch(f"{url}/{first['id']}", json={"resolved": False}).get_json()["open"] == 2

    assert bia.delete(f"{url}/{first['id']}").status_code == 403
    r = admin.delete(f"{url}/{first['id']}").get_json()
    assert [c["body"] for c in r["comments"]] == ["geral"]
    assert db.get_db().execute("SELECT COUNT(*) FROM video_comments").fetchone()[0] == 1   # the replies went along


def test_bad_comments_are_refused(env, tmp_path):
    web, db, _ = env
    path = _video(db, tmp_path)["play_path"]
    other = _video(db, tmp_path, "b")["play_path"]
    ana = _client(web, "ana@x.com")
    url = "/api/video/comments"
    for extra in ({"body": "  "}, {"body": "x" * 2001}, {"body": "x", "time": -1}, {"body": "x", "time": "12"}):
        assert ana.post(url, json={"video_path": path, **extra}).status_code == 400, extra
    cid = ana.post(url, json={"video_path": path, "body": "x"}).get_json()["comments"][0]["id"]
    assert ana.post(url, json={"video_path": other, "body": "y", "parent_id": cid}).status_code == 404
    assert ana.post(url, json={"video_path": "/nada.mp4", "body": "x"}).status_code == 404
    assert web.app.test_client().get(url, query_string={"video_path": path}).status_code == 401


def test_review_status_reaches_library_and_assistant(env, tmp_path):
    web, db, _ = env
    from shared import agent, library, review
    video = _video(db, tmp_path)
    _video(db, tmp_path, "b")
    ana = _client(web, "ana@x.com")
    put = lambda s: ana.put("/api/video/review", json={"video_path": video["play_path"], "status": s})
    assert put("pronto").status_code == 400
    assert put("approved").get_json()["review"]["status"] == "approved"
    assert put("changes").get_json()["review"]["status"] == "changes"
    review.add(video["id"], 1, "ver o áudio", 3)

    videos = library.attach_tech(library.listing("http://busca.invalida", {}))
    result = library.query(videos, {"review": "changes"})
    assert [v["video_name"] for v in result["items"]] == ["a"] and result["items"][0]["open_comments"] == 1
    assert result["facets"]["review"] == {"changes": 1, "none": 1}
    line = agent.describe_video(result["items"][0])
    assert "precisa de ajuste" in line and "1 comentário" in line
    assert agent._LIBRARY_ARGS["review_status"] == "review"

    assert put("").get_json()["review"] is None


def test_every_web_module_is_copied_into_the_image():
    """The Dockerfile copies the modules one by one: one left out brings the container down on startup."""
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "web"
    copied = (web / "Dockerfile").read_text()
    assert [f.name for f in web.glob("*.py") if f"COPY web/{f.name} " not in copied] == []
