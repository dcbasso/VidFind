"""Tela Início: o que revisar, comentários abertos e o que chegou há pouco."""

from __future__ import annotations

from test_recipes import _client, env  # noqa: F401  (mesma montagem de app e usuários)


def test_home_lists_review_queue_comments_and_recent(env, tmp_path):
    web, db, _ = env
    from shared import review
    videos = {n: db.upsert_video(raw_path=str(tmp_path / f"{n}.mp4"), folder="RAW", name=n) for n in ("a", "b", "c")}
    review.set_status(videos["a"]["id"], "review", 1)
    review.set_status(videos["b"]["id"], "changes", 1)
    review.set_status(videos["c"]["id"], "approved", 1)
    review.add(videos["a"]["id"], 1, "primeiro", 3)
    review.add(videos["a"]["id"], 1, "segundo")
    first = review.thread(videos["a"]["id"], {"id": 1})["comments"][0]["id"]
    review.add(videos["a"]["id"], 1, "resposta", parent_id=first)

    data = _client(web, "ana@x.com").get("/api/home").get_json()
    assert [v["video_name"] for v in data["to_review"]] == ["b", "a"] and data["to_review_total"] == 2
    assert [c["body"] for c in data["comments"]] == ["segundo", "primeiro"] and data["comments_total"] == 2
    assert data["comments"][1]["replies"] == 1 and data["comments"][1]["video_path"] == videos["a"]["play_path"]
    assert {v["video_name"] for v in data["recent"]} == {"a", "b", "c"}
    assert "raw_path" not in data["recent"][0]
    assert web.app.test_client().get("/api/home").status_code == 401
