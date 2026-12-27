"""Audio quality: real measurements with ffmpeg, problems flagged and the Library filter."""
from __future__ import annotations

import subprocess

from shared import audio_quality, library, tech
from test_recipes import _client, env  # noqa: F401


def _make(path, source, filters="anull"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-af", filters,
                    "-c:a", "pcm_s16le", str(path)], check=True)


def test_measures_loudness_silence_and_waveform(tmp_path):
    _make(tmp_path / "a.wav", "sine=frequency=440:duration=10", "volume=0.9,volume=enable='between(t,2,8)':volume=0")
    data = audio_quality.analyze(str(tmp_path / "a.wav"))
    assert -50 < data["lufs"] < 0 and data["true_peak"] < 0 and len(data["channels"]) == 1
    assert data["silence_total"] >= 5 and "long_silence" in audio_quality.issues_of(data)
    assert len(data["peaks"]) == 100 and max(data["peaks"]) > 5 and data["peaks"][50] == 0


def test_flags_clipping_dead_channel_and_phase(tmp_path):
    cases = {"clipping": "volume=40", "dead_channel": "pan=stereo|c0=c0|c1=0*c0",
             "phase": "pan=stereo|c0=c0|c1=-1*c0"}
    for issue, filters in cases.items():
        _make(tmp_path / f"{issue}.wav", "sine=frequency=440:duration=3", filters)
        assert issue in audio_quality.issues_of(audio_quality.analyze(str(tmp_path / f"{issue}.wav"))), issue
    _make(tmp_path / "mute.wav", "anullsrc=r=48000:cl=mono:d=3")
    assert audio_quality.issues_of(audio_quality.analyze(str(tmp_path / "mute.wav"))) == ["silent"]


def test_scan_runs_once_and_library_filters_by_issue(env, tmp_path):
    web, db, _ = env
    _make(tmp_path / "s.wav", "anullsrc=r=48000:cl=mono:d=2")
    video = db.upsert_video(raw_path=str(tmp_path / "s.wav"), folder="RAW", name="s")
    ana, q = _client(web, "ana@x.com"), {"video_path": video["play_path"]}
    tech.scan()
    assert ana.get("/api/audio/quality", query_string=q).get_json()["status"] == "pending"
    assert audio_quality.scan() == 1 and audio_quality.scan() == 0
    body = ana.get("/api/audio/quality", query_string=q).get_json()
    assert body["status"] == "ok" and body["tracks"][0]["issues"] == ["silent"]

    items = library.attach_tech([{"video_id": video["id"], "video_name": "s", "video_path": video["play_path"],
                                  "raw_path": video["raw_path"], "folder": "RAW"}])
    assert [v["video_name"] for v in library.query(items, {"quality": "silent"})["items"]] == ["s"]
    assert library.query(items, {"quality": "ok"})["items"] == []
    assert ana.get("/api/audio/quality", query_string={"video_path": "/nada"}).status_code == 404
