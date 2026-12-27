"""Cut, fade and normalization; queue, names and the who-speaks reading."""
from __future__ import annotations

import pytest

from shared import audio_edit, audio_quality, speakers
from test_audio_tracks import media  # noqa: F401
from test_recipes import env  # noqa: F401


def test_trim_fade_and_normalize(media, tmp_path):
    *_, voice = media
    out = str(tmp_path / "o.wav")
    audio_edit.export(voice, out, "wav", adjust=audio_edit.adjustments(
        {"start": "0.5", "end": 2.5, "fade_in": 0.5, "fade_out": "0.5", "normalize": "-23"}, 3.0), rate=44100)
    data = audio_quality.analyze(out)
    assert len(data["peaks"]) == 20 and abs(data["lufs"] + 23) < 2.5 and data["peaks"][0] < data["peaks"][10]


@pytest.mark.parametrize("values", [{"start": "x"}, {"start": 5}, {"end": 0}, {"fade_in": 99},
                                    {"fade_in": 2, "fade_out": 2}, {"normalize": -20}, {"start": "nan"}])
def test_bad_adjustments_are_refused(values):
    with pytest.raises(audio_edit.AudioError):
        audio_edit.adjustments(values, 3.0)


def test_speaker_job_does_not_change_item_state_and_names_are_kept(media):
    ana, db, film, voice = media
    body = {"video_path": voice, "count": 2}
    r = ana.post("/api/audio/speakers", json=body)
    assert r.status_code == 201
    job = db.get_job_detail(r.get_json()["job_id"])
    assert [s["step_type"] for s in job["steps"]] == ["speakers"] and job["options"]["speaker_count"] == 2
    assert ana.post("/api/audio/speakers", json=body).status_code == 409
    assert ana.post("/api/audio/speakers", json={"video_path": voice, "count": 99}).status_code == 400
    listed = {v["play_path"]: v for v in db.list_catalog_videos()}
    assert not listed[voice].get("latest_job_id")

    video = db.get_video_by_path(voice)
    speakers.save(video["id"], speakers.relabel([{"start": 0, "end": 1, "speaker": 7}, {"start": 1, "end": 3, "speaker": 2}]))
    r = ana.put("/api/audio/speakers/names", json={"video_path": voice, "names": {"1": "Ana", "2": " "}})
    assert [(s["id"], s["name"], s["seconds"]) for s in r.get_json()["speakers"]] == [(1, "Ana", 1.0), (2, "", 2.0)]
    assert ana.put("/api/audio/speakers/names", json={"video_path": film, "names": {"1": "x"}}).status_code == 404


def test_lines_are_grouped_by_voice():
    np = pytest.importorskip("numpy")
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    vectors = np.stack([a, b, a, b, (a * 0.9 + b * 0.436)])
    assert speakers.assign(vectors, [3, 3, 3, 3, 0.8]) in ([0, 1, 0, 1, 0], [1, 0, 1, 0, 1])   # the short one follows the voice
    assert len(set(speakers.assign(vectors[:4], [3, 3, 3, 3], count=1))) == 1
    noise = np.stack([a] * 20 + [b * 0.9 - a * 0.436])          # a 2 s leftover does not become a person
    assert set(speakers.assign(noise, [3] * 20 + [2])) == {0}
    assert len(set(speakers.assign(noise, [3] * 20 + [2], count=2))) == 2
