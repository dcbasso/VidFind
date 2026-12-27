# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Moving videos between collections: applies to the catalog and to search. The files stay where they are on disk, because
subtitles, conversions and cuts are found by path (which is also the identity in the index)."""

from __future__ import annotations

from typing import Callable

from shared import db


class Busy(Exception):
    """There is a running job: it would write the old collection into the index."""


def folder_for(collection_folder: str) -> str:
    return f"RAW/{collection_folder}" if collection_folder else "RAW"


def move(videos: list[dict], collection_folder: str, reindex: Callable[[list[str], str], None],
         db_path: str | None = None) -> int:
    """`reindex(paths, folder)` updates search; if it fails, nothing changes in the catalog."""
    target = folder_for(collection_folder)
    conn = db.get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            ids = [v["id"] for v in videos]
            marks = ",".join("?" * len(ids))
            if conn.execute(f"SELECT 1 FROM jobs WHERE status IN ('running','canceling') AND video_id IN ({marks})",
                            ids).fetchone():
                raise Busy()
            reindex([v["play_path"] for v in videos], target)
            conn.execute(f"UPDATE videos SET folder = ?, updated_at = ? WHERE id IN ({marks})",
                         (target, db.utc_now(), *ids))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return len(videos)
