"""Creation (phase 4): animation from the approved frame, assembly with ffmpeg and simulated narration."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import wave

import pytest

from test_create_images import env, REPO_ROOT  # noqa: F401  (reused fixture)

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sem ffmpeg")


def _frame_png(path, color):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s=320x180", "-frames:v", "1",
                    str(path)], check=True)


def _project(c, dialogue):
    return c.post("/api/create/projects", json={"name": "v", "data": {"format": "16:9", "scenes": [
        {"title": "a", "action": "um", "seconds": 1, "dialogue": dialogue},
        {"title": "b", "action": "dois", "seconds": 1}]}}).get_json()["item"]


@needs_ffmpeg
def test_video_needs_frames_then_assembles(env, monkeypatch, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    p = _project(ana, [{"speaker": "N", "text": "Olá: isto é 100% 'um' teste."}])
    url = f"/api/create/projects/{p['id']}"
    first, second = [s["id"] for s in p["data"]["scenes"]]
    assert ana.post(url + "/video", json={"narration": False}).get_json()["scenes"] == "1, 2"
    assert ana.post(url + "/images", json={"target": "clip", "scene_id": first}).status_code in (400, 409)

    folder = gen_mod.folder(p["id"])
    folder.mkdir(parents=True, exist_ok=True)
    for sid, color in ((first, "red"), (second, "blue")):
        img = ana.post(url + "/images", json={"target": "scene", "scene_id": sid}).get_json()["images"][0]
        _frame_png(folder / f"{img['id']}.png", color)
        db_mod.finish_create_image(img["id"], file=f"{img['id']}.png")
        ana.post(f"/api/create/images/{img['id']}/approve", json={})

    assert ana.post(url + "/video", json={}).get_json()["error"] == "tts_not_installed"
    import shared.video as video_mod

    def fake_speak(text, voice, language, out):
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\0\0" * 48000)
        return 2.0

    monkeypatch.setattr(video_mod, "speak", fake_speak)
    monkeypatch.setattr(video_mod, "tts_ready", lambda: True)
    r = ana.post(url + "/video", json={"subtitles": True})
    assert r.status_code == 202, r.get_json()
    vid = r.get_json()["images"][0]["id"]

    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    while indexer.run_next_image() and db_mod.get_create_image(vid)["status"] in ("queued", "running"):
        pass
    done = db_mod.get_create_image(vid)
    assert done["status"] == "done", done["error"]
    seconds = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(folder / done["file"])], capture_output=True, text=True).stdout)
    assert 3.4 < seconds < 3.9          # scene 1 stretched by the narration (2.6 s) + scene 2 (1 s)
    part = ana.get(f"/api/create/images/{vid}/file", headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and len(part.data) == 10


def test_migration_accepts_new_targets(tmp_path):
    import sqlite3
    sys.path.insert(0, str(REPO_ROOT))
    from shared import db
    path = str(tmp_path / "old.db")
    db.init_db(path)
    conn = sqlite3.connect(path)
    old = conn.execute("SELECT sql FROM sqlite_master WHERE name='create_images'").fetchone()[0]
    conn.execute("DROP TABLE create_images")
    conn.execute(old.replace(",'clip','video','audiobook'", ""))
    conn.commit(), conn.close()
    db.init_db(path)
    sql = sqlite3.connect(path).execute("SELECT sql FROM sqlite_master WHERE name='create_images'").fetchone()[0]
    assert "'clip','video','audiobook'" in sql


def test_animation_graph_is_consistent():
    sys.path.insert(0, str(REPO_ROOT))
    from shared import imagegen
    graph = imagegen.workflow("wan22_5b", "p", ["a.png"], 832, 480, 1, imagegen.clip_frames(9))
    assert graph["latent"]["inputs"]["length"] == 121
    for node in graph.values():
        for value in node["inputs"].values():
            if isinstance(value, list):
                assert value[0] in graph


@needs_ffmpeg
def test_music_and_fade(env, monkeypatch, tmp_path):  # noqa: F811
    client, db_mod, gen_mod, ready = env
    ready()
    ana = client("ana@x.com")
    p = _project(ana, [])
    url = f"/api/create/projects/{p['id']}"
    folder = gen_mod.folder(p["id"])
    folder.mkdir(parents=True, exist_ok=True)
    for sid in [s["id"] for s in p["data"]["scenes"]]:
        img = ana.post(url + "/images", json={"target": "scene", "scene_id": sid}).get_json()["images"][0]
        _frame_png(folder / f"{img['id']}.png", "white")
        db_mod.finish_create_image(img["id"], file=f"{img['id']}.png")
        ana.post(f"/api/create/images/{img['id']}/approve", json={})

    assert ana.post(url + "/video", json={"music": True}).get_json()["error"] == "music_missing"
    bad = ana.post(url + "/music", data={"file": (io.BytesIO(b"#EXTM3U\nfile:///etc/passwd"), "x.mp3")})
    assert bad.get_json()["error"] == "file_invalid"
    tone = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", str(tone)],
                   check=True)
    r = ana.post(url + "/music", data={"file": (io.BytesIO(tone.read_bytes()), "a.mp3")})
    assert r.status_code == 201 and ana.get(url + "/music").get_json()["music"] == "mp3"

    vid = ana.post(url + "/video", json={"narration": False, "music": True, "transition": "fade"}).get_json()
    vid = vid["images"][0]["id"]
    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    while indexer.run_next_image() and db_mod.get_create_image(vid)["status"] in ("queued", "running"):
        pass
    done = db_mod.get_create_image(vid)
    assert done["status"] == "done", done["error"]
    log = subprocess.run(["ffmpeg", "-i", str(folder / done["file"]), "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    assert float(log.split("mean_volume:")[1].split()[0]) > -60        # the (short) music track repeated and is audible
    assert ana.delete(url + "/music").get_json()["music"] is None


@needs_ffmpeg
def test_audiobook_has_chapters(env, monkeypatch):  # noqa: F811
    import json
    client, db_mod, gen_mod, _ = env
    ana = client("ana@x.com")
    p = ana.post("/api/create/projects", json={"name": "Livro = teste", "data": {"output": "ebook", "book": {
        "author": "Ana", "chapters": [{"title": "Um", "text": "Primeira frase. Segunda."}, {"title": "vazio", "text": ""},
                                      {"title": "Dois", "text": "Fim."}]}}}).get_json()["item"]
    url = f"/api/create/projects/{p['id']}/book/audiobook"
    assert ana.post(url, json={}).get_json()["error"] == "tts_not_installed"
    import shared.video as video_mod
    spoken = []

    def fake_speak(text, voice, language, out):
        spoken.append(text)
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\0\0" * 24000)
        return 1.0

    monkeypatch.setattr(video_mod, "speak", fake_speak)
    monkeypatch.setattr(video_mod, "tts_ready", lambda: True)
    sys.path.insert(0, str(REPO_ROOT / "indexer"))
    import indexer
    for fmt in ("m4b", "mp3"):
        r = ana.post(url, json={"format": fmt})
        assert r.status_code == 202, r.get_json()
        iid = r.get_json()["images"][0]["id"]
        assert indexer.run_next_image()
        done = db_mod.get_create_image(iid)
        assert done["status"] == "done", done["error"]
        info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_format", "-of", "json",
                                          str(gen_mod.folder(p["id"]) / done["file"])],
                                         capture_output=True, text=True).stdout)
        assert [c["tags"]["title"] for c in info["chapters"]] == ["Um", "Dois"]
        assert info["format"]["tags"]["title"] == "Livro = teste"
    assert spoken[:3] == ["Livro = teste. Ana", "Um", "Primeira frase. Segunda."]
    db_mod.set_setting("ebook_formats", "pdf")
    assert ana.post(url, json={}).get_json()["error"] == "format_disabled"


def test_chunks_keep_sentences():
    sys.path.insert(0, str(REPO_ROOT))
    from shared import video
    text = "Uma frase. " * 30 + "\n" + "palavra " * 100
    parts = video.chunks(text, 100)
    assert all(0 < len(p) <= 100 for p in parts)
    assert " ".join(parts).split() == text.split()


@needs_ffmpeg
def test_scene_refs_and_trim(tmp_path):
    sys.path.insert(0, str(REPO_ROOT))
    from shared import creation, video
    sc = creation.clean_scene({"elements": [1, 2, 3, 4], "refs": [4, 2, 9], "trim_start": 1, "trim_end": "2.5"},
                              {1, 2, 3, 4}, set())
    assert sc["refs"] == [2, 4] and (sc["trim_start"], sc["trim_end"]) == (1.0, 2.5)
    with pytest.raises(creation.CreationError):
        creation.clean_scene({"trim_start": 3, "trim_end": 3.2}, set(), set())
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:d=2", str(clip)], check=True)
    spec = {"format": "16:9", "narration": False, "subtitles": False}
    for trim in ([0.5, 1.5], [4.0, 0]):          # normal excerpt and start beyond the end of the clip
        seconds = video.segment(0, {"clip": clip, "seconds": 2, "lines": [], "trim": trim}, (320, 180), tmp_path, spec)
        assert abs(video._duration(tmp_path / "seg0.mp4") - seconds) < 0.2
