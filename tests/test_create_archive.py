"""Create area with the archive: frame and excerpt of a video, recorded source, queue and times/tokens."""

from __future__ import annotations

import importlib
import subprocess
import sys

from test_create_images import env, REPO_ROOT, _element  # noqa: F401  (reused fixture)
from test_create_video import needs_ffmpeg


def _source(db_mod, tmp_path):
    path = tmp_path / "entrevista.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=4:r=24", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(path)], check=True)
    db_mod.upsert_video(raw_path=str(path), play_path=str(path), name="Entrevista", duration=4.0)
    return str(path)


def _probe(path, entries, *select):
    return subprocess.run(["ffprobe", "-v", "error", *select, "-show_entries", entries, "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True).stdout.strip()


@needs_ffmpeg
def test_frame_and_excerpt_keep_the_source(env, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    video_path = _source(db_mod, tmp_path)

    el = _element(ana)
    url = f"/api/create/elements/{el['id']}/images/from-video"
    assert ana.post(url, json={"video_path": "/nada.mp4", "time": 1, "target": "candidate"}).status_code == 404
    assert ana.post(url, json={"video_path": video_path, "time": 99, "target": "candidate"}).status_code == 400
    r = ana.post(url, json={"video_path": video_path, "time": 1.5, "target": "candidate"})
    assert r.status_code == 201, r.get_json()
    frame = r.get_json()["images"][0]
    assert frame["source"] == {"name": "Entrevista", "start": 1.5, "end": None, "path": video_path}
    assert frame["started_at"] and frame["finished_at"]
    assert ana.get(f"/api/create/images/{frame['id']}/file").data.startswith(b"\x89PNG")

    project = ana.post("/api/create/projects", json={"name": "p", "data": {"format": "16:9", "scenes": [
        {"title": "a", "action": "um", "seconds": 1}]}}).get_json()["item"]
    url = f"/api/create/projects/{project['id']}"
    sid = project["data"]["scenes"][0]["id"]
    body = {"video_path": video_path, "target": "clip", "scene_id": sid, "start": 1, "end": 3}
    assert ana.post(url + "/images/from-video", json={**body, "end": 1.1}).status_code == 400
    r = ana.post(url + "/images/from-video", json=body)
    assert r.status_code == 202, r.get_json()
    clip = r.get_json()["images"][0]
    queued = ana.get("/api/jobs").get_json()["creations"]
    assert [c["status"] for c in queued if c["id"] == clip["id"]] == ["queued"]
    assert not client("root@x.com").get("/api/jobs").get_json()["creations"]      # someone else's item

    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    importlib.reload(indexer)
    assert indexer.run_next_image()
    done = db_mod.get_create_image(clip["id"])
    assert done["status"] == "done", done["error"]
    assert done["started_at"] and done["finished_at"]
    ana.post(f"/api/create/images/{clip['id']}/approve", json={})

    r = ana.post(url + "/video", json={"narration": False})
    assert r.status_code == 202, r.get_json()
    made = r.get_json()["images"][0]
    assert [s["name"] for s in made["sources"]] == ["Entrevista"]
    assert indexer.run_next_image()
    out = db_mod.get_create_image(made["id"])
    assert out["status"] == "done", out["error"]
    path = gen_mod.folder(project["id"]) / out["file"]
    assert 1.8 < float(_probe(path, "format=duration")) < 2.3      # the whole excerpt, not the scene's 1 s
    level = subprocess.run(["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    assert float(level.split("max_volume:")[1].split()[0]) > -40   # the original sound is still there


def test_step_and_creation_tokens_accumulate(env, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    video = db_mod.upsert_video(raw_path=str(tmp_path / "v.mp4"), name="v")
    job = db_mod.create_job(video_id=video["id"], created_by=None,
                            options={"primary_lang": "pt-BR", "generate_subtitles": True})
    step = job["steps"][0]["id"]
    db_mod.add_step_tokens(step, 10, 5)
    db_mod.add_step_tokens(step, 2, 3)
    got = db_mod.list_jobs()[0]["steps"][0]
    assert (got["prompt_tokens"], got["completion_tokens"]) == (12, 8)


@needs_ffmpeg
def test_continue_creates_next_scene_from_last_frame(env, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    video_path = _source(db_mod, tmp_path)
    project = ana.post("/api/create/projects", json={"name": "p", "data": {"format": "16:9", "scenes": [
        {"title": "a", "action": "um", "seconds": 7}, {"title": "z", "action": "fim"}]}}).get_json()["item"]
    url = f"/api/create/projects/{project['id']}"
    first = project["data"]["scenes"][0]["id"]
    clip = ana.post(url + "/images/from-video", json={"video_path": video_path, "target": "clip", "scene_id": first,
                                                      "start": 0, "end": 3}).get_json()["images"][0]
    assert ana.post(f"/api/create/images/{clip['id']}/continue").status_code == 409     # still in the queue

    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    importlib.reload(indexer)
    assert indexer.run_next_image()
    assert client("root@x.com").post(f"/api/create/images/{clip['id']}/continue").status_code == 404

    r = ana.post(f"/api/create/images/{clip['id']}/continue")
    assert r.status_code == 201, r.get_json()
    scenes = r.get_json()["item"]["data"]["scenes"]
    assert [s["title"] for s in scenes] == ["a", "a", "z"]
    assert scenes[1]["id"] == r.get_json()["scene_id"] != first
    assert scenes[1]["action"] == "" and scenes[0]["seconds"] <= 3
    images = ana.get(url + "/images").get_json()["images"]
    frame = next(i for i in images if i["scene_id"] == scenes[1]["id"])
    assert frame["approved"] and frame["status"] == "done" and frame["source"]["name"] == "Entrevista"
    assert next(i for i in images if i["id"] == clip["id"])["approved"]
    assert ana.get(f"/api/create/images/{frame['id']}/file").data.startswith(b"\x89PNG")
