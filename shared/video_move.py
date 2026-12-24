# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Mudar vídeos de coleção: vale no catálogo e na busca. Os arquivos ficam onde estão no disco, porque
legendas, conversões e cortes são achados pelo caminho (que também é a identidade no índice)."""

from __future__ import annotations

from typing import Callable

from shared import db


class Busy(Exception):
    """Há job em execução: ele gravaria a coleção antiga no índice."""


def folder_for(collection_folder: str) -> str:
    return f"RAW/{collection_folder}" if collection_folder else "RAW"


def move(videos: list[dict], collection_folder: str, reindex: Callable[[list[str], str], None],
         db_path: str | None = None) -> int:
    """`reindex(paths, folder)` atualiza a busca; se falhar, nada muda no catálogo."""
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
