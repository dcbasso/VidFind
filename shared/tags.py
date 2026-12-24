"""Tags dos vídeos: compartilhadas por todos. Qualquer um cria e marca; só o admin apaga do cadastro."""

from __future__ import annotations

from shared import db

MAX_NAME = 40


class TagError(ValueError):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def clean_name(name: str) -> str:
    name = " ".join(str(name or "").split())
    if not name or len(name) > MAX_NAME or "," in name:
        raise TagError("invalid_name")
    return name


def _query(sql: str, args: tuple = (), db_path: str | None = None) -> list[dict]:
    conn = db.get_db(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def list_tags(db_path: str | None = None) -> list[dict]:
    rows = _query("SELECT t.id, t.name, COUNT(vt.video_id) AS videos FROM tags t "
                  "LEFT JOIN video_tags vt ON vt.tag_id = t.id GROUP BY t.id", db_path=db_path)
    return sorted(rows, key=lambda r: r["name"].casefold())


def of_video(video_id: int, db_path: str | None = None) -> list[dict]:
    rows = _query("SELECT t.id, t.name FROM tags t JOIN video_tags vt ON vt.tag_id = t.id WHERE vt.video_id = ?",
                  (video_id,), db_path)
    return sorted(rows, key=lambda r: r["name"].casefold())


def by_video(db_path: str | None = None) -> dict[int, list[str]]:
    """video_id → nomes, para a listagem do acervo (uma consulta só)."""
    out: dict[int, list[str]] = {}
    for r in _query("SELECT vt.video_id, t.name FROM video_tags vt JOIN tags t ON t.id = vt.tag_id", db_path=db_path):
        out.setdefault(r["video_id"], []).append(r["name"])
    return {k: sorted(v, key=str.casefold) for k, v in out.items()}


def attach(video_id: int, name: str, user_id: int | None, db_path: str | None = None) -> None:
    """Marca o vídeo, criando a tag se ainda não existe (maiúsculas não diferenciam)."""
    name, now = clean_name(name), db.utc_now()
    conn = db.get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        tag_id = next((r["id"] for r in conn.execute("SELECT id, name FROM tags")
                       if r["name"].casefold() == name.casefold()), None)
        if tag_id is None:
            tag_id = conn.execute("INSERT INTO tags (name, created_by, created_at) VALUES (?, ?, ?)",
                                  (name, user_id, now)).lastrowid
        conn.execute("INSERT OR IGNORE INTO video_tags (video_id, tag_id, created_by, created_at) VALUES (?, ?, ?, ?)",
                     (video_id, tag_id, user_id, now))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def detach(video_id: int, tag_id: int, db_path: str | None = None) -> None:
    _query("DELETE FROM video_tags WHERE video_id = ? AND tag_id = ?", (video_id, tag_id), db_path)


def delete(tag_id: int, db_path: str | None = None) -> None:
    conn = db.get_db(db_path)
    try:
        if not conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,)).rowcount:
            raise TagError("not_found", 404)
    finally:
        conn.close()
