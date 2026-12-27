"""Deletion of a video and of everything that is only its own.

Rules: only exact-name files go into the list (no prefix or "similar"), inside the
video/subtitle volumes, and never a file that another video uses. Videos created from
this one stay: they only lose the link (`videos.source_video_id` becomes NULL).
"""

import re
from pathlib import Path
from typing import Callable

from shared import derived as derived_items
from shared.db import get_db

# Mirrored folders where the conversion writes the versions of the same clip (see indexer._target_transcode_path)
RESOLUTION_DIRS = ("4k", "1080p", "720p")
_LANG_SRT = re.compile(r"\.([a-z]{2}(-[A-Z]{2})?)\.srt$")


class Busy(Exception):
    """There is a running job for this video."""


def _inside(path: str | Path, base: Path) -> Path | None:
    p = Path(path).resolve()
    return p if p.is_relative_to(base) and p != base else None


def _rows(conn, sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _running(conn, video_id: int) -> bool:
    return conn.execute("SELECT 1 FROM jobs WHERE video_id = ? AND status IN ('running','canceling') LIMIT 1",
                        (video_id,)).fetchone() is not None


def _srt_key(path: str, videos: Path) -> Path:
    """Subtitle path without extension, relative to the volume (same computation as the indexer)."""
    p = Path(path).resolve()
    rel = p.relative_to(videos) if p.is_relative_to(videos) else Path(p.name)
    return rel.with_suffix("")


def _mirrors(raw: str, videos: Path) -> list[Path]:
    """Paths where the other-resolution versions of this original would be."""
    p = Path(raw).resolve()
    if not p.is_relative_to(videos):
        return []
    parts = p.relative_to(videos).parts
    if len(parts) < 2 or parts[0] != "RAW":
        return []
    return [videos.joinpath(tok, *parts[1:-1], f"{p.stem}_{tok}.mp4") for tok in RESOLUTION_DIRS]


def _plan(conn, video: dict, videos_path: str, srt_path: str, db_path: str | None = None) -> dict:
    vid = video["id"]
    videos, srt = Path(videos_path).resolve(), Path(srt_path).resolve()
    others = _rows(conn, "SELECT raw_path, play_path FROM videos WHERE id != ?", vid)
    others_files = _rows(conn, "SELECT path FROM video_files WHERE video_id != ?", vid)
    used = {str(Path(p).resolve()) for o in others for p in (o["raw_path"], o["play_path"])}
    used |= {str(Path(f["path"]).resolve()) for f in others_files}

    own = [video["raw_path"], video["play_path"]]
    own += [f["path"] for f in _rows(conn, "SELECT path FROM video_files WHERE video_id = ?", vid)]
    # another original with the same name (a.mov and a.mp4) would generate the same mirrors: there is no way to know whose they are
    mirrors = set(_mirrors(video["raw_path"], videos))
    for o in others:
        mirrors -= set(_mirrors(o["raw_path"], videos))
    own += [str(m) for m in sorted(mirrors)]

    cuts = _rows(conn, "SELECT id, user_id, output_path, promoted_video_id FROM ai_edit_plans WHERE video_id = ?", vid)
    edits_base = videos / ".edits"
    outputs = [c["output_path"] for c in cuts if c["output_path"] and _inside(c["output_path"], edits_base)]

    converted_base = videos / ".converted"
    formats = derived_items.conversions_of(vid, db_path)      # they live on the source video
    outputs += [c["output_path"] for c in formats
                if c["output_path"] and _inside(c["output_path"], converted_base)]
    outputs += [c["output_path"] for c in _rows(conn, "SELECT output_path FROM conversions WHERE video_id = ?", vid)
                if c["output_path"] and _inside(c["output_path"], converted_base)]

    files: list[Path] = []
    for candidate in own + outputs:
        p = _inside(candidate, videos)
        if p and p.is_file() and str(p) not in used and p not in files:
            files.append(p)

    subtitles: list[Path] = []
    taken = {_srt_key(p, videos) for p in used}
    for key in {_srt_key(p, videos) for p in own[:2]} - taken:
        folder = srt / key.parent
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            lang = _LANG_SRT.search(f.name)
            stem = f.name[:lang.start()] if lang else f.name.removesuffix(".srt")
            if f.suffix == ".srt" and stem == key.name and f not in subtitles:
                subtitles.append(f)

    derived = _rows(conn, "SELECT id, name, play_path FROM videos WHERE source_video_id = ? ORDER BY name", vid)
    index_paths = [p for p in dict.fromkeys([video["play_path"], video["raw_path"]]) if str(Path(p).resolve()) not in used]
    return {"files": files, "subtitles": subtitles, "cuts": cuts, "derived": derived, "index_paths": index_paths,
            "formats": [c["id"] for c in formats],
            "comments": conn.execute("SELECT COUNT(*) FROM video_comments WHERE video_id = ?", (vid,)).fetchone()[0],
            "bytes": sum(f.stat().st_size for f in files), "busy": _running(conn, vid)}


def preview(video: dict, videos_path: str, srt_path: str, db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        return _plan(conn, video, videos_path, srt_path, db_path)
    finally:
        conn.close()


def delete(video: dict, videos_path: str, srt_path: str, clear_index: Callable[[list[str]], None],
           db_path: str | None = None) -> dict:
    """Deletes the video. `clear_index(paths)` removes the search documents; if it fails, nothing is deleted.

    The write lock is held until the COMMIT, so the worker cannot pick up a job midway."""
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            plan = _plan(conn, video, videos_path, srt_path, db_path)
            if plan["busy"]:
                raise Busy()
            clear_index(plan["index_paths"])
            conn.executemany("DELETE FROM conversions WHERE id = ?", [(i,) for i in plan["formats"]])
            conn.execute("DELETE FROM videos WHERE id = ?", (video["id"],))   # jobs, cuts and files in cascade
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    root = Path(videos_path).resolve()
    failed = []
    for f in plan["files"] + plan["subtitles"]:
        try:
            f.unlink(missing_ok=True)
            if f.parent.parent in (root / ".edits", root / ".converted") and not any(f.parent.iterdir()):
                f.parent.rmdir()
        except OSError:
            if f.exists():
                failed.append(str(f))
    plan["failed"] = failed
    return plan
