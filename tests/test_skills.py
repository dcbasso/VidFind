"""Skills de conteúdo (passo 4): parser SKILL.md, importação, revisão/ativação e execução. Sem rede/modelo reais."""

from __future__ import annotations

import importlib
import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))

SKILL = """---
name: YouTube Content
description: >
  Turn a transcript
  into chapters.
license: MIT
metadata:
  author: someone
---

# YouTube Content

## Setup
Install yt-dlp and set the API key.

## Output Formats
Chapters: one per topic, `MM:SS Title`.

## Workflow
1. Read the transcript.
2. Write the chapters.

## Pitfalls
Do not hallucinate.
"""


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod
    import shared.ai as ai_mod
    import shared.rag as rag_mod
    import shared.skills as sk_mod
    import ai_routes, ask_routes, skill_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, sk_mod, ai_routes, ask_routes, skill_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, skill_routes


def _login(client, db_mod, email, role):
    if not db_mod.has_any_user():
        db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    if email != "root@x.com":
        db_mod.create_user(email=email, name=role, password="secretpassword", role=role)
    assert client.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    return buf.getvalue()


# ── parser / adaptação ───────────────────────────────────────────────────────

def test_parse_skill_md():
    from shared import skills
    p = skills.parse_skill_md(SKILL)
    assert p["name"] == "youtube-content" and p["license"] == "MIT"
    assert p["description"] == "Turn a transcript into chapters."
    assert p["body"].startswith("# YouTube Content")


def test_parse_rejects_invalid():
    from shared import skills
    for bad in ("sem frontmatter", "---\ndescription: x\n---\ncorpo", "---\nname: a\n---\n"):
        with pytest.raises(skills.SkillError):
            skills.parse_skill_md(bad)


def test_suggest_trim_drops_setup_sections():
    from shared import skills
    out = skills.suggest_trim(skills.parse_skill_md(SKILL)["body"])
    assert "Setup" not in out and "Pitfalls" not in out
    assert "Output Formats" in out and "Workflow" in out
    assert skills.suggest_trim("# Setup\nso isso") == "# Setup\nso isso"   # nunca devolve vazio


def test_suggest_trim_ignores_headings_inside_code_fences():
    from shared import skills
    body = "# Tool\n\n## Helper script\n```bash\n# comment\npython scripts/x.py\n```\n\n## Output Formats\nChapters."
    out = skills.suggest_trim(body)
    assert "scripts/x.py" not in out and "# comment" not in out and "Output Formats" in out


def test_read_zip_detects_scripts():
    from shared import skills
    ok = skills.read_zip(_zip({"pack/SKILL.md": SKILL, "pack/refs/a.md": "x"}))
    assert ok["has_scripts"] is False and ok["files"] == ["refs/a.md"]
    sc = skills.read_zip(_zip({"SKILL.md": SKILL, "scripts/run.py": "print(1)"}))
    assert sc["has_scripts"] is True
    with pytest.raises(skills.SkillError):
        skills.read_zip(_zip({"README.md": "x"}))
    with pytest.raises(skills.SkillError):
        skills.read_zip(b"not a zip")


def test_fetch_url_rejects_http_and_internal(monkeypatch):
    from shared import skills
    with pytest.raises(skills.SkillError):
        skills.fetch_url("http://example.com/SKILL.md")
    with pytest.raises(skills.SkillError):
        skills.fetch_url("https://localhost/SKILL.md")
    assert skills._raw_url("https://github.com/o/r/blob/main/a/SKILL.md") == \
        "https://raw.githubusercontent.com/o/r/main/a/SKILL.md"


def test_format_transcript_truncates(monkeypatch):
    from shared import skills
    monkeypatch.setattr(skills, "MAX_TRANSCRIPT_CHARS", 60)
    segs = [{"start": 1.2, "text": "a" * 30}, {"start": 9, "text": "b" * 30}]
    txt, cut = skills.format_transcript(segs)
    assert cut is True and txt.startswith("[00:01] aaa") and "bbb" not in txt


def test_format_transcript_clock_format():
    from shared import skills
    short, _ = skills.format_transcript([{"start": 87.4, "text": "x"}])
    assert short == "[01:27] x"
    long, _ = skills.format_transcript([{"start": 5, "text": "a"}, {"start": 3725, "text": "b"}])
    assert long.splitlines() == ["[00:00:05] a", "[01:02:05] b"]


# ── rotas ────────────────────────────────────────────────────────────────────

def test_import_review_activate_and_visibility(env):
    app_mod, db_mod, _ = env
    admin = app_mod.app.test_client()
    _login(admin, db_mod, "root@x.com", "admin")
    r = admin.post("/api/skills/import", json={"text": SKILL})
    assert r.status_code == 201
    sk = r.get_json()["skill"]
    assert sk["status"] == "pending"
    assert admin.post("/api/skills/import", json={"text": SKILL}).status_code == 409
    assert admin.post("/api/skills/import", json={"text": "lixo"}).status_code == 400

    ed = app_mod.app.test_client()
    _login(ed, db_mod, "ed@x.com", "editor")
    assert ed.get("/api/skills").get_json()["skills"] == []          # pendente: invisível
    assert ed.get("/api/skills/all").status_code == 403
    assert ed.post("/api/skills/import", json={"text": SKILL}).status_code == 403

    trimmed = admin.post(f"/api/skills/{sk['id']}/suggest").get_json()["body"]
    assert "Setup" not in trimmed
    r = admin.patch(f"/api/skills/{sk['id']}", json={"body": trimmed, "status": "active"})
    assert r.status_code == 200 and r.get_json()["skill"]["status"] == "active"
    assert [s["name"] for s in ed.get("/api/skills").get_json()["skills"]] == ["youtube-content"]

    admin.patch(f"/api/skills/{sk['id']}", json={"roles": ["admin"]})
    assert ed.get("/api/skills").get_json()["skills"] == []          # perfil não liberado


def test_skill_with_scripts_needs_admin_confirmation(env):
    app_mod, db_mod, _ = env
    admin = app_mod.app.test_client()
    _login(admin, db_mod, "root@x.com", "admin")
    r = admin.post("/api/skills/import", data={"file": (io.BytesIO(_zip({"SKILL.md": SKILL, "scripts/a.sh": "ls"})), "s.zip")})
    assert r.status_code == 201 and r.get_json()["skill"]["has_scripts"] is True
    r = admin.patch(f"/api/skills/{r.get_json()['skill']['id']}", json={"status": "active"})
    assert r.status_code == 409 and r.get_json()["error"] == "confirm_scripts"


def _chunks(*texts):
    return [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=t))]) for t in texts]


def _events(resp):
    out = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        ev, data = block.split("\n", 1)
        out.append((ev.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


def test_run_skill_streams_and_saves_in_user_conversation(env, monkeypatch):
    app_mod, db_mod, routes = env
    p = db_mod.create_ai_provider("L", "ollama", "http://x:1")
    db_mod.add_ai_model(p["id"], "m")
    sent = {}
    monkeypatch.setattr(routes.rag, "fetch_transcript", lambda *a: [
        {"start": 5.1, "text": "olá mundo", "video_name": "v1"}])

    def fake_chat(prov, model, messages, **kw):
        sent["messages"] = messages
        return iter(_chunks("00:05 Abertura", " [1]"))
    monkeypatch.setattr(routes.ai, "chat", fake_chat)

    admin = app_mod.app.test_client()
    _login(admin, db_mod, "root@x.com", "admin")
    sid = admin.post("/api/skills/import", json={"text": SKILL}).get_json()["skill"]["id"]
    ed = app_mod.app.test_client()
    _login(ed, db_mod, "ed@x.com", "editor")
    assert ed.post(f"/api/skills/{sid}/run", json={"video_path": "/v/v1.mp4"}).status_code == 404  # pendente
    admin.patch(f"/api/skills/{sid}", json={"status": "active"})

    assert ed.post(f"/api/skills/{sid}/run", json={}).status_code == 400
    r = ed.post(f"/api/skills/{sid}/run", json={"video_path": "/v/v1.mp4", "instruction": "curto"})
    ev = _events(r)
    assert ev[0][0] == "meta" and ev[-1][0] == "done"
    assert ev[-1][1]["answer"] == "00:05 Abertura [1]"                  # texto da skill não é filtrado por citações
    assert sent["messages"][0]["content"].startswith("# YouTube Content")
    assert "[00:05] olá mundo" in sent["messages"][1]["content"] and "Pedido: curto" in sent["messages"][1]["content"]
    cid = ev[0][1]["conversation_id"]
    assert [m["role"] for m in ed.get(f"/api/ai/conversations/{cid}").get_json()["conversation"]["messages"]] == ["user", "assistant"]
    assert admin.get(f"/api/ai/conversations/{cid}").status_code == 404   # isolamento


def test_run_without_transcript(env, monkeypatch):
    app_mod, db_mod, routes = env
    p = db_mod.create_ai_provider("L", "ollama", "http://x:1")
    db_mod.add_ai_model(p["id"], "m")
    monkeypatch.setattr(routes.rag, "fetch_transcript", lambda *a: [])
    admin = app_mod.app.test_client()
    _login(admin, db_mod, "root@x.com", "admin")
    sid = admin.post("/api/skills/import", json={"text": SKILL}).get_json()["skill"]["id"]
    admin.patch(f"/api/skills/{sid}", json={"status": "active"})
    r = admin.post(f"/api/skills/{sid}/run", json={"video_path": "/v/x.mp4"})
    assert r.status_code == 404 and r.get_json()["error"] == "no_transcript"
