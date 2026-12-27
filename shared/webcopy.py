# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Web copy: when the browser cannot open the original (MPEG-2, H.265, MKV, AC-3…), VidFind generates an
H.264 MP4 next to it, on its own. The original does not change and the copy is a conversion like the others (it shows up in
Files, it can be deleted). `web_copies` stores the decision per item, so as not to measure again or recreate what
the person deleted."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared import convert, tech
from shared.db import (create_conversion, create_job, get_db, list_conversions, set_conversion_job, utc_now)
from shared.media import is_audio, is_image, run_ffprobe

PRESET = "webcopy"
NAME = "Cópia para web"
PRIORITY = 1                        # below what the person asks for (5): does not delay the transcription of a new file
_MP4 = ("mp4", "m4v", "mov")
_AUDIO_OK = ("aac", "mp3", "opus", "vorbis", "flac")


def playable(ext: str, info: dict) -> bool:
    """Does the `<video>` of current browsers open this file, with sound? `info` is the one from `tech.describe`."""
    video, audio = info.get("video"), info.get("audio") or []
    if not video:
        return True                                     # without a picture there is nothing to convert here
    if audio and audio[0].get("codec") not in _AUDIO_OK:
        return False                                    # AC-3 in an MP4 plays muted
    if ext in _MP4:
        codec = video.get("codec")
        return codec == "av1" or (codec == "h264" and video.get("pix_fmt") in (None, "yuv420p", "yuvj420p"))
    return ext == "webm" and video.get("codec") in ("vp8", "vp9", "av1")


def _spec(info: dict) -> dict:
    video = info["video"]
    keep = video.get("codec") == "h264" and video.get("pix_fmt") == "yuv420p"      # only swap the container
    big = not keep and (video.get("height") or 0) > 1080
    return {"kind": "video", "cont": "mp4", "vcodec": "orig" if keep else "h264", "res": "1080" if big else "orig",
            "acodec": "aac", "abr": "192"}


def _current(video_id: int, db_path: str | None) -> int | None:
    """The copy that already exists or is on its way."""
    for row in list_conversions(video_id=video_id, db_path=db_path):
        if row["preset"] == PRESET and (row["output_path"] or row["job_status"] not in (None, "canceled", "failed", "completed")):
            return row["id"]
    return None


def _remember(video_id: int, conversion_id: int | None, db_path: str | None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("INSERT OR REPLACE INTO web_copies (video_id, conversion_id, checked_at) VALUES (?, ?, ?)",
                     (video_id, conversion_id, utc_now()))
    finally:
        conn.close()


def queue(video: dict, user_id: int | None, db_path: str | None = None) -> tuple[int, int | None]:
    """Queues the copy: (conversion, job). If there already is one, returns it without a new job.
    Raises ConvertError when the original cannot be read."""
    found = _current(video["id"], db_path)
    if found:
        return found, None
    src = convert.source_info(video["raw_path"])
    info = tech.describe(run_ffprobe(Path(video["raw_path"])) or {})
    src["fps_mode"] = tech.frame_timing(video["raw_path"]).get("mode")
    spec, tracks = convert.validate(_spec(info), None, src)
    cid = create_conversion(video["id"], user_id, "", PRESET, spec, tracks, True,
                            convert.estimate(spec, tracks, src), db_path=db_path)
    job = create_job(video_id=video["id"], created_by=user_id, priority=PRIORITY,
                     options={"conversion_ids": [cid], "conversion_names": [NAME]}, db_path=db_path)
    set_conversion_job([cid], job["id"], db_path=db_path)
    _remember(video["id"], cid, db_path)
    return cid, job["id"]


def sweep(db_path: str | None = None, min_age: int = 60) -> int:
    """Checks the items not seen yet and queues the copy of those the browser cannot open. Runs in the worker:
    applies to what just came in and to the old archive. An item with a job in progress waits its turn."""
    before = (datetime.now(timezone.utc) - timedelta(seconds=min_age)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_db(db_path)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT v.* FROM videos v WHERE v.play_path = v.raw_path AND v.created_at <= ? "
            "AND NOT EXISTS (SELECT 1 FROM web_copies w WHERE w.video_id = v.id) "
            "AND NOT EXISTS (SELECT 1 FROM derived_items d WHERE d.video_id = v.id) "
            "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.video_id = v.id "
            "                AND j.status NOT IN ('completed', 'failed', 'canceled'))", (before,))]
    finally:
        conn.close()
    made = 0
    for video in rows:
        path = Path(video["raw_path"])
        if is_audio(path.name) or is_image(path.name) or not path.is_file():
            continue
        try:
            probe = run_ffprobe(path)
            if not probe or playable(path.suffix.lower().lstrip("."), tech.describe(probe)):
                _remember(video["id"], None, db_path)
                continue
            queue(video, video.get("created_by"), db_path)
            made += 1
        except Exception as exc:                        # one odd file does not stop the others
            _remember(video["id"], None, db_path)
            print(f"⚠️ Web copy of {path.name}: {exc}", file=sys.stderr, flush=True)
    return made
