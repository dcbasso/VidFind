"""Envio em lote: cancelar um envio apaga o arquivo parcial, só de quem enviou e antes de terminar."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_recipes import _client, env  # noqa: F401


@pytest.fixture
def web_db(env, tmp_path, monkeypatch):
    web, db, _ = env
    monkeypatch.setattr(web, "VIDEOS_PATH", str(tmp_path))
    return web, db, tmp_path


def _start(client, name="fala.mp3"):
    r = client.post("/api/uploads/init", json={"filename": name, "total_size": 4})
    return r.get_json()["upload"]["id"]


def test_cancel_upload(web_db):
    web, db, root = web_db
    ana = _client(web, "ana@x.com")
    upload = _start(ana)
    part = root / ".uploads" / f"{upload}.part"
    assert part.exists()

    assert _client(web, "bia@x.com").delete(f"/api/uploads/{upload}").status_code == 404
    assert part.exists()

    assert ana.delete(f"/api/uploads/{upload}").status_code == 200
    assert not part.exists()
    assert ana.get(f"/api/uploads/{upload}").status_code == 404
