"""Audio in the archive: upload, names that do not collide, job without scenes and filter by type."""

from __future__ import annotations

from test_profile_debug import env  # noqa: F401  (fixture)
from test_ask import _login

from shared import library
from shared.media import free_name, is_audio


def test_audio_name_never_matches_a_video_name(tmp_path):
    (tmp_path / "entrevista.mp4").write_bytes(b"x")
    taken = free_name(tmp_path, "entrevista.wav")
    assert taken.name != "entrevista.wav" and taken.suffix == ".wav" and taken.stem.startswith("entrevista_")
    assert free_name(tmp_path, "outra.wav").name == "outra.wav"
    assert free_name(tmp_path, "entrevista.mov").name == "entrevista.mov"     # between videos nothing changes
    assert is_audio("a/B.FLAC") and not is_audio("a/b.mp4") and not is_audio(None)


def test_audio_job_only_transcribes_and_cannot_be_cut(env):
    app_mod, db, _ = env
    c = app_mod.app.test_client()
    _login(c, db, "root@x.com", "admin")
    assert c.post("/api/uploads/init", json={"filename": "fala.mp3", "total_size": 10}).status_code == 201
    assert c.post("/api/uploads/init", json={"filename": "fala.exe", "total_size": 10}).status_code == 400

    video = db.upsert_video(name="fala", folder="RAW", raw_path="/v/RAW/fala.mp3", play_path="/v/RAW/fala.mp3")
    r = c.post("/api/jobs", json={"video_id": video["id"], "generate_scenes": True, "resolutions": ["720p"]})
    steps = [s["step_type"] for s in db.get_job_detail(r.get_json()["job"]["id"])["steps"]]
    assert steps == ["subtitle:pt-BR"]
    r = c.post("/api/edits/manual", json={"video_id": video["id"], "start": 0, "end": 2})
    assert r.status_code == 400 and r.get_json()["error"] == "audio_not_supported"


def test_library_separates_audio_from_video():
    items = [{"video_name": n, "video_path": n, "raw_path": n, "tech": None, "status": "ready", "folder": "RAW"}
             for n in ("a.mp4", "b.wav")]
    result = library.query(items, {"kind": "audio"})
    assert [v["video_name"] for v in result["items"]] == ["b.wav"]
    assert result["facets"]["kind"] == {"video": 1, "audio": 1}
