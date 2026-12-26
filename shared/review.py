"""Comentários no instante do vídeo e status de revisão. Só para quem tem login."""

from __future__ import annotations

import math

from shared import db

STATUSES = ("review", "changes", "approved")
MAX_BODY = 2000


class ReviewError(ValueError):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def _query(sql: str, args: tuple = (), db_path: str | None = None) -> list[dict]:
    conn = db.get_db(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def thread(video_id: int, user: dict, db_path: str | None = None) -> dict:
    """Comentários (com respostas) na ordem do vídeo, os gerais no fim, e o status de revisão."""
    rows = _query("SELECT c.id, c.parent_id, c.user_id, c.time, c.body, c.resolved_at, c.created_at, "
                  "u.name AS author, r.name AS resolved_by FROM video_comments c "
                  "LEFT JOIN users u ON u.id = c.user_id LEFT JOIN users r ON r.id = c.resolved_by "
                  "WHERE c.video_id = ? ORDER BY c.id", (video_id,), db_path)
    for row in rows:
        mine = row.pop("user_id") == user["id"]
        row["can_delete"] = mine or user.get("role") == "admin"
        row["replies"] = []
    roots = {r["id"]: r for r in rows if r["parent_id"] is None}
    for row in rows:
        if row["parent_id"] in roots:
            roots[row["parent_id"]]["replies"].append(row)
    ordered = sorted(roots.values(), key=lambda r: (r["time"] is None, r["time"] or 0, r["id"]))
    review = _query("SELECT v.status, v.updated_at, u.name AS updated_by FROM video_reviews v "
                    "LEFT JOIN users u ON u.id = v.updated_by WHERE v.video_id = ?", (video_id,), db_path)
    return {"comments": ordered, "open": sum(1 for r in ordered if not r["resolved_at"]),
            "review": review[0] if review else None}


def _comment(comment_id: int, db_path: str | None = None) -> dict:
    rows = _query("SELECT * FROM video_comments WHERE id = ?", (comment_id,), db_path)
    if not rows:
        raise ReviewError("not_found", 404)
    return rows[0]


def add(video_id: int, user_id: int, body, time=None, parent_id=None, db_path: str | None = None) -> None:
    text = str(body or "").strip()
    if not text or len(text) > MAX_BODY:
        raise ReviewError("invalid_body")
    if parent_id is not None:
        parent = _comment(parent_id, db_path)
        if parent["video_id"] != video_id:
            raise ReviewError("not_found", 404)
        parent_id, time = parent["parent_id"] or parent["id"], None     # resposta de resposta vai para a conversa
    if time is not None:
        if isinstance(time, bool) or not isinstance(time, (int, float)) or not math.isfinite(time) or time < 0:
            raise ReviewError("invalid_time")
    _query("INSERT INTO video_comments (video_id, parent_id, user_id, time, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
           (video_id, parent_id, user_id, time, text, db.utc_now()), db_path)


def resolve(comment_id: int, user_id: int, resolved: bool, db_path: str | None = None) -> int:
    """Marca a conversa como resolvida (ou reabre). Devolve o vídeo."""
    row = _comment(comment_id, db_path)
    if row["parent_id"] is not None:
        raise ReviewError("not_a_thread")
    _query("UPDATE video_comments SET resolved_at = ?, resolved_by = ? WHERE id = ?",
           (db.utc_now() if resolved else None, user_id if resolved else None, comment_id), db_path)
    return row["video_id"]


def delete(comment_id: int, user: dict, db_path: str | None = None) -> int:
    """Apaga o comentário (e as respostas dele). Só quem escreveu ou o admin."""
    row = _comment(comment_id, db_path)
    if row["user_id"] != user["id"] and user.get("role") != "admin":
        raise ReviewError("forbidden", 403)
    _query("DELETE FROM video_comments WHERE id = ?", (comment_id,), db_path)
    return row["video_id"]


def set_status(video_id: int, status: str, user_id: int, db_path: str | None = None) -> None:
    if not status:
        _query("DELETE FROM video_reviews WHERE video_id = ?", (video_id,), db_path)
        return
    if status not in STATUSES:
        raise ReviewError("invalid_status")
    _query("INSERT INTO video_reviews (video_id, status, updated_by, updated_at) VALUES (?, ?, ?, ?) "
           "ON CONFLICT(video_id) DO UPDATE SET status = excluded.status, updated_by = excluded.updated_by, "
           "updated_at = excluded.updated_at", (video_id, status, user_id, db.utc_now()), db_path)


def by_video(db_path: str | None = None) -> tuple[dict[int, str], dict[int, int]]:
    """Para o Acervo: video_id → status e video_id → comentários abertos."""
    statuses = {r["video_id"]: r["status"] for r in _query("SELECT video_id, status FROM video_reviews", db_path=db_path)}
    opened = {r["video_id"]: r["n"] for r in _query(
        "SELECT video_id, COUNT(*) AS n FROM video_comments WHERE parent_id IS NULL AND resolved_at IS NULL "
        "GROUP BY video_id", db_path=db_path)}
    return statuses, opened


def open_comments(limit: int, db_path: str | None = None) -> tuple[list[dict], int]:
    """Comentários abertos de todo o acervo, os mais novos primeiro, e quantos são ao todo."""
    where = "c.parent_id IS NULL AND c.resolved_at IS NULL"
    rows = _query("SELECT c.id, c.time, c.body, c.created_at, u.name AS author, v.name AS video_name, "
                  "v.play_path AS video_path, (SELECT COUNT(*) FROM video_comments r WHERE r.parent_id = c.id) AS replies "
                  "FROM video_comments c JOIN videos v ON v.id = c.video_id LEFT JOIN users u ON u.id = c.user_id "
                  f"WHERE {where} ORDER BY c.id DESC LIMIT ?", (limit,), db_path)
    total = _query(f"SELECT COUNT(*) AS n FROM video_comments c WHERE {where}", db_path=db_path)[0]["n"]
    return rows, total
