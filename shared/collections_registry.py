"""Collections: name and description on top of the archive folders.

`folder` is the directory on disk (immutable: it is part of the file paths and of the index);
`name` is only the label on screen, so renaming moves nothing.
"""

from __future__ import annotations

import sqlite3

from shared import db
from shared.media import sanitize_rel_folder

# First level that separates copies of the same material, not collections.
PREFIXES = ("RAW", "4k", "1080p", "720p", "CONVERTED")
_PREFIXES_LOWER = {p.lower() for p in PREFIXES}
MAX_NAME, MAX_DESCRIPTION = 200, 500


class CollectionError(ValueError):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def key_of(folder: str) -> str:
    """Folder stored on the video/index → collection folder ('' = no collection)."""
    parts = [p for p in str(folder or "").replace("\\", "/").split("/") if p and p != "."]
    if parts and parts[0].lower() in _PREFIXES_LOWER:
        parts = parts[1:]
    return "/".join(parts)


def variants(folder: str) -> list[str]:
    """All `folder` values that belong to the collection."""
    key = key_of(folder)
    if not key:
        return [".", *PREFIXES]
    return [key, *(f"{p}/{key}" for p in PREFIXES)]


def meili_filter(value: str) -> str:
    """Meilisearch filter for the collection (name or folder)."""
    quoted = ", ".join('"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' for v in variants(resolve(value)))
    return f"folder IN [{quoted}]"


def resolve(value: str, db_path: str | None = None) -> str:
    """Accepts the collection name or the folder (with or without prefix) and returns the folder."""
    value = str(value or "").strip()
    try:
        conn = db.get_db(db_path)
        try:
            rows = conn.execute("SELECT folder, name FROM collections").fetchall()
        finally:
            conn.close()
    except (OSError, sqlite3.Error):   # without the registry, search goes on by folder
        rows = []
    for r in rows:
        if r["name"].casefold() == value.casefold():
            return r["folder"]
    return key_of(value)


def list_collections(db_path: str | None = None) -> list[dict]:
    conn = db.get_db(db_path)
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM collections").fetchall()]
        counts: dict[str, int] = {}
        for r in conn.execute("SELECT folder, COUNT(*) AS n FROM videos GROUP BY folder").fetchall():
            key = key_of(r["folder"])
            counts[key] = counts.get(key, 0) + r["n"]
    finally:
        conn.close()
    for row in rows:
        row["videos"] = counts.get(row["folder"], 0)
    return sorted(rows, key=lambda r: r["name"].casefold())


def get(collection_id: int, db_path: str | None = None) -> dict:
    row = next((c for c in list_collections(db_path) if c["id"] == collection_id), None)
    if not row:
        raise CollectionError("not_found", 404)
    return row


def _clean(name: str, description: str) -> tuple[str, str]:
    name, description = str(name or "").strip(), str(description or "").strip()
    if not name or len(name) > MAX_NAME:
        raise CollectionError("invalid_name")
    if len(description) > MAX_DESCRIPTION:
        raise CollectionError("invalid_description")
    return name, description


def _check_name_free(conn, name: str, collection_id: int | None = None) -> None:
    for r in conn.execute("SELECT id, name FROM collections").fetchall():
        if r["id"] != collection_id and r["name"].casefold() == name.casefold():
            raise CollectionError("duplicate", 409)


def create(name: str, description: str, user_id: int | None, db_path: str | None = None) -> dict:
    name, description = _clean(name, description)
    folder = sanitize_rel_folder(name)
    # reserved names and hidden folders (ignored by the scan) do not become collections
    if (not folder or folder != key_of(folder)
            or any(p.startswith((".", "_")) for p in folder.split("/"))):
        raise CollectionError("invalid_name")
    now = db.utc_now()
    conn = db.get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_name_free(conn, name)
        if conn.execute("SELECT 1 FROM collections WHERE folder = ?", (folder,)).fetchone():
            raise CollectionError("duplicate", 409)
        cur = conn.execute(
            "INSERT INTO collections (folder, name, description, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)", (folder, name, description, user_id, now, now))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return get(cur.lastrowid, db_path)


def update(collection_id: int, name: str | None, description: str | None, db_path: str | None = None) -> dict:
    current = get(collection_id, db_path)
    name, description = _clean(current["name"] if name is None else name,
                               current["description"] if description is None else description)
    conn = db.get_db(db_path)
    try:
        _check_name_free(conn, name, collection_id)
        conn.execute("UPDATE collections SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                     (name, description, db.utc_now(), collection_id))
    finally:
        conn.close()
    return get(collection_id, db_path)


def delete(collection_id: int, db_path: str | None = None) -> None:
    """Only deletes an empty collection; the directory on disk is not touched. The default one (folder '') always stays."""
    current = get(collection_id, db_path)
    if not current["folder"]:
        raise CollectionError("default", 409)
    if current["videos"]:
        raise CollectionError("in_use", 409)
    conn = db.get_db(db_path)
    try:
        conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
    finally:
        conn.close()
