"""Audio tracks: export, save as a new item and replace or add a track without touching the original."""
from __future__ import annotations

import subprocess

import pytest

from shared import tech
from test_recipes import _client, env  # noqa: F401
from test_tech import _make


@pytest.fixture
def media(env, tmp_path, monkeypatch):
    web, db, _ = env
    import audio_routes
    monkeypatch.setattr(audio_routes, "VIDEOS_PATH", str(tmp_path))
    raw = tmp_path / "RAW"
    raw.mkdir()
    _make(raw / "filme.mp4", size="320x240", audios=2)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=3", str(raw / "voz.wav")], check=True)
    for name in ("filme.mp4", "voz.wav"):
        db.upsert_video(raw_path=str(raw / name), folder="RAW", name=name.split(".")[0])
    tech.scan()
    return _client(web, "ana@x.com"), db, str(raw / "filme.mp4"), str(raw / "voz.wav")


def test_export_and_save_a_track(media):
    ana, db, film, _ = media
    r = ana.get("/api/audio/export", query_string={"video_path": film, "track": 2, "format": "mp3"})
    assert r.status_code == 200 and r.data[:3] == b"ID3" and "filme.mp3" in r.headers["Content-Disposition"]
    assert ana.get("/api/audio/export", query_string={"video_path": film, "track": 3}).status_code == 400
    assert ana.get("/api/audio/export", query_string={"video_path": film, "format": "exe"}).status_code == 400

    r = ana.post("/api/audio/save", json={"video_path": film, "format": "flac", "name": "../../so audio"})
    made = db.get_video_by_path(r.get_json()["video"]["video_path"])
    assert r.status_code == 201 and made["raw_path"].endswith("/RAW/so audio.flac") and made["source_video_id"]


@pytest.mark.parametrize("mode,tracks", [("add", 3), ("replace", 1)])
def test_track_creates_a_new_video(media, mode, tracks):
    ana, db, film, voice = media
    r = ana.post("/api/audio/track", json={"video_path": film, "audio_path": voice, "mode": mode, "language": "por"})
    assert r.status_code == 201
    new = r.get_json()["video"]["video_path"]
    info = tech.describe(tech.run_ffprobe(__import__("pathlib").Path(new)))
    assert new != film and len(info["audio"]) == tracks and info["audio"][-1]["language"] == "por" and info["video"]


def test_track_refuses_wrong_kinds_and_values(media):
    ana, _, film, voice = media
    for body in ({"video_path": voice, "audio_path": voice, "mode": "add"},
                 {"video_path": film, "audio_path": film, "mode": "add"},
                 {"video_path": film, "audio_path": voice, "mode": "x"},
                 {"video_path": film, "audio_path": voice, "mode": "add", "language": "português"}):
        assert ana.post("/api/audio/track", json=body).status_code == 400
