# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Archive items taken from a video: the audio of a track (or excerpt) and a frame.

The item is a catalog video like any other (`videos.source_video_id` says where it came from) and has its
own file in RAW, so it keeps existing if the video is deleted. It does not go through the queue: the speech is already
indexed on the video, and indexing again would show each excerpt twice in search.

One audio gathers the conversions of the same video, track and excerpt: the other formats are its files."""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

from shared.collections_registry import key_of
from shared.db import get_db, get_video_by_id, list_audio_conversions, upsert_video
from shared.media import free_name, is_audio, sanitize_filename, sanitize_rel_folder

# the item is born with the first format that gets ready; with several already ready, this order applies
PREFERRED = ("flac", "wav", "m4a", "mp3", "opus")
_lock = threading.Lock()                              # the worker syncs from more than one thread


def clock(seconds: float) -> str:
    """Instant for a file name: 1m23s, 1h02m03s."""
    s = int(seconds)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def key_of_spec(spec: dict) -> tuple[int, float, float | None]:
    end = spec.get("end")
    return int(spec.get("track") or 1), float(spec.get("start") or 0), None if end is None else float(end)


def info(video_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM derived_items WHERE video_id = ?", (video_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def ids(db_path: str | None = None) -> set[int]:
    conn = get_db(db_path)
    try:
        return {r["video_id"] for r in conn.execute("SELECT video_id FROM derived_items")}
    finally:
        conn.close()


def items_of(source_id: int, db_path: str | None = None) -> dict[tuple, int]:
    """(track, start, end) → audio item already created from this video."""
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT d.* FROM derived_items d JOIN videos v ON v.id = d.video_id "
                            "WHERE d.kind = 'audio' AND v.source_video_id = ?", (source_id,)).fetchall()
    finally:
        conn.close()
    return {(r["track"], r["start_s"], r["end_s"]): r["video_id"] for r in rows}


def target_dir(videos_path: str, source: dict) -> tuple[Path, str]:
    """(folder on disk, catalog folder) of the source video's collection."""
    folder = sanitize_rel_folder(key_of(source["folder"]))
    target = Path(videos_path) / "RAW" / folder
    target.mkdir(parents=True, exist_ok=True)
    return target, f"RAW/{folder}" if folder else "RAW"


def add(source: dict, dest: Path, folder: str, kind: str, *, track: int | None = None, start: float = 0,
        end: float | None = None, duration: float | None = None, width: int | None = None,
        height: int | None = None, created_by: int | None = None, db_path: str | None = None) -> dict:
    """Registers the file `dest`, already written, as an item derived from `source`."""
    video = upsert_video(raw_path=str(dest), play_path=str(dest), folder=folder, name=dest.stem, duration=duration,
                         width=width, height=height, size_bytes=dest.stat().st_size, created_by=created_by,
                         primary_lang=source.get("primary_lang") or "pt-BR", db_path=db_path)
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE videos SET source_video_id = ? WHERE id = ?", (source["id"], video["id"]))
        conn.execute("INSERT OR REPLACE INTO derived_items (video_id, kind, track, start_s, end_s) "
                     "VALUES (?, ?, ?, ?, ?)", (video["id"], kind, track, start, end))
    finally:
        conn.close()
    return video


def filename(source_name: str, label: str, suffix: str) -> str:
    safe = sanitize_filename(f"{source_name[:100]} - {label}{suffix}")
    return safe if safe.endswith(suffix) else safe + suffix


def sync(videos_path: str, db_path: str | None = None) -> int:
    """Creates the item of each audio taken from a video that does not have one yet (includes old conversions)."""
    made = 0
    with _lock:
        known: dict[int, dict] = {}
        for row in sorted(list_audio_conversions(db_path=db_path), key=lambda r: _rank(r["spec"])):
            if row.get("step_status") != "completed" or is_audio(row["raw_path"]):
                continue
            path = Path(row["output_path"])
            if not path.is_file():
                continue
            vid, key = row["video_id"], key_of_spec(row["spec"])
            items = known.setdefault(vid, items_of(vid, db_path))
            if key in items:
                continue
            source = get_video_by_id(vid, db_path)
            track, start, end = key
            label = f"audio {track}"
            if start or end is not None:
                label += f" {clock(start)}-{clock(end)}" if end is not None else f" {clock(start)}+"
            target, folder = target_dir(videos_path, source)
            dest = free_name(target, filename(source["name"], label, path.suffix))
            try:
                os.link(path, dest)                   # same volume: does not take up the space twice
            except OSError:
                shutil.copyfile(path, dest)
            duration = (row.get("info") or {}).get("duration")
            if duration is None and source.get("duration"):
                duration = max(0.0, (end if end is not None else source["duration"]) - start)
            items[key] = add(source, dest, folder, "audio", track=track, start=start, end=end, duration=duration,
                             created_by=row.get("user_id"), db_path=db_path)["id"]
            made += 1
    return made


def _rank(spec: dict) -> int:
    fmt = spec.get("fmt")
    return PREFERRED.index(fmt) if fmt in PREFERRED else len(PREFERRED)


def conversions_of(video_id: int, db_path: str | None = None) -> list[dict]:
    """The files, in other formats, of the audio this item represents."""
    item = info(video_id, db_path)
    if not item or item["kind"] != "audio":
        return []
    video = get_video_by_id(video_id, db_path)
    source_id = video and video.get("source_video_id")
    if not source_id:
        return []
    key = (item["track"], item["start_s"], item["end_s"])
    return [r for r in list_audio_conversions(source_id, db_path) if key_of_spec(r["spec"]) == key]
