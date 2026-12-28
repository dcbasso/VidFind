"""Edit worker with real ffmpeg (step 7). Skips if ffmpeg or the indexer dependencies are missing."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("meilisearch")
if not shutil.which("ffmpeg"):
    pytest.skip("ffmpeg ausente", allow_module_level=True)

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "indexer"))


def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True).stdout
    d = json.loads(out)
    kinds = {s["codec_type"]: s for s in d["streams"]}
    return float(d["format"]["duration"]), kinds


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "v.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_OUTPUT_PATH", str(tmp_path / "srt"))
    import shared.db as db_mod
    importlib.reload(db_mod)
    db_mod.init_db()
    import indexer as idx
    importlib.reload(idx)
    src = tmp_path / "talk.mp4"
    # 12 s: 0-4 tone, 4-8 silence, 8-12 tone (640x360 video)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=12",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                    "-af", "volume=enable='between(t,4,8)':volume=0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(src)], check=True, capture_output=True)
    user = db_mod.create_user(email="a@x.com", name="A", password="secretpassword", role="editor")
    vid = db_mod.upsert_video(raw_path=str(src), play_path=str(src), folder=".", name="talk", duration=12.0)
    return db_mod, idx, user, vid, tmp_path, src


def _run(world, plan, srt=None):
    db_mod, idx, user, vid, root, src = world
    if srt:
        dest = idx._srt_dest_for_video(str(src), "", True)
        dest.write_text(srt, encoding="utf-8")
    p = db_mod.create_edit_plan(user["id"], vid["id"], plan)
    p = db_mod.approve_edit_plan(p["id"], user["id"])
    job = db_mod.claim_next_job("w1")
    idx.execute_job(job, None, None, "w1")
    return db_mod.get_edit_plan(p["id"], user["id"]), db_mod.get_job_detail(p["job_id"])


def test_cut_vertical_keeps_original(world):
    plan = {"summary": "", "ops": [{"op": "cut", "segments": [{"start": 0, "end": 3}, {"start": 9, "end": 11}]},
                                   {"op": "vertical", "mode": "crop"}]}
    before = world[5].read_bytes()
    e, job = _run(world, plan)
    assert job["status"] == "completed", job.get("error_message")
    dur, kinds = _probe(e["output_path"])
    assert 4.5 < dur < 5.6 and (kinds["video"]["width"], kinds["video"]["height"]) == (1080, 1920) and "audio" in kinds
    assert ".edits" in e["output_path"] and world[5].read_bytes() == before     # original intact


def test_remove_silence_shortens(world):
    e, job = _run(world, {"summary": "", "ops": [{"op": "remove_silence", "min_silence": 1, "threshold_db": -40}]})
    assert job["status"] == "completed", job.get("error_message")
    assert _probe(e["output_path"])[0] < 9.5          # the ~4 s of silence were removed


def test_burn_subtitles_and_missing_srt_fails_cleanly(world):
    plan = {"summary": "", "ops": [{"op": "burn_subtitles"}]}
    e, job = _run(world, plan)
    assert job["status"] == "failed" and "subtitle" in job["error_message"]
    srt = "1\n00:00:01,000 --> 00:00:03,000\nola mundo\n"
    db_mod, idx, user, vid, root, src = world
    # new plan (the previous one failed); now with subtitles
    e2, job2 = _run(world, plan, srt=srt)
    assert job2["status"] == "completed", job2.get("error_message")
    assert not list(Path(e2["output_path"]).parent.glob("sub.srt"))      # temporary file removed


def test_worker_refuses_unapproved_plan(world):
    db_mod, idx, user, vid, root, src = world
    p = db_mod.create_edit_plan(user["id"], vid["id"], {"summary": "", "ops": [{"op": "vertical", "mode": "crop"}]})
    job = db_mod.create_job(video_id=vid["id"], created_by=user["id"], options={"edit_plan_id": p["id"]})
    claimed = db_mod.claim_next_job("w1")
    idx.execute_job(claimed, None, None, "w1")
    assert db_mod.get_job_detail(job["id"])["status"] == "failed"
    assert not (root / ".edits").exists()


def test_upscale_whole_video(world):
    op = {"op": "upscale", "engine": "lanczos", "height": 1080, "sharpen": True}
    e, job = _run(world, {"summary": "", "ops": [op]})
    assert job["status"] == "completed", job.get("error_message")
    dur, kinds = _probe(e["output_path"])
    assert (kinds["video"]["width"], kinds["video"]["height"]) == (1920, 1080) and 11.5 < dur < 12.5
