"""Edição por plano (passo 7): validação do plano, comando ffmpeg, rotas (plano → aprovação) e isolamento."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))

from shared import edits  # noqa: E402


# ── módulo puro ──────────────────────────────────────────────────────────────

def test_extract_json_tolerates_fences_and_prose():
    assert edits.extract_json('Claro!\n```json\n{"ops": []}\n```') == {"ops": []}
    assert edits.extract_json('texto {"a": {"b": "}"}} fim') == {"a": {"b": "}"}}
    with pytest.raises(edits.EditError):
        edits.extract_json("sem json aqui")


def test_validate_normalizes_and_clamps():
    p = edits.validate_plan({"summary": " x ", "ops": [
        {"op": "cut", "segments": [{"start": "1.5", "end": 61}]}, {"op": "vertical"}]}, 60)
    assert p["ops"][0]["segments"] == [{"start": 1.5, "end": 60.0}]     # estouro pequeno é aparado
    assert p["ops"][1] == {"op": "vertical", "mode": "crop"} and p["summary"] == "x"


@pytest.mark.parametrize("raw,code", [
    ({"ops": [{"op": "shell", "cmd": "rm -rf /"}]}, "op_unknown"),
    ({"ops": [{"op": "vertical"}, {"op": "vertical"}]}, "op_repeated"),
    ({"ops": []}, "plan_empty"),
    ({"ops": [{"op": "cut", "segments": [{"start": 0, "end": 0.1}]}]}, "segment_too_short"),
    ({"ops": [{"op": "cut", "segments": [{"start": 70, "end": 80}]}]}, "param_out_of_range"),
    ({"ops": [{"op": "cut", "segments": [{"start": -1, "end": 5}]}]}, "param_out_of_range"),
    ({"ops": [{"op": "cut", "segments": []}]}, "segments_invalid"),
    ({"ops": [{"op": "cut"}]}, "segments_invalid"),
    ({"ops": [{"op": "remove_silence", "threshold_db": -5}]}, "param_out_of_range"),
    ({"ops": [{"op": "vertical", "mode": "x; rm"}]}, "param_invalid"),
    ({"ops": [{"op": "cut", "segments": [{"start": True, "end": 5}]}]}, "param_invalid"),
    ("texto", "plan_invalid"),
])
def test_validate_rejects(raw, code):
    with pytest.raises(edits.EditError, match=code):
        edits.validate_plan(raw, 60)


def test_drop_silences_and_remap():
    assert edits.drop_silences([(0, 10)], [(2, 4)]) == [(0, 2.15), (3.85, 10)]
    assert edits.drop_silences([(0, 3)], [(0.1, 2.9)]) == []          # sobras < 0.5 s somem
    assert edits.drop_silences([(0, 3)], [(0.1, 2.9)], min_keep=0.2) == [(0, 0.25), (2.75, 3)]
    cues = [{"start": 1, "end": 3, "text": "a"}, {"start": 8, "end": 9, "text": "b"}]
    out = edits.remap_cues(cues, [(2, 4), (8, 10)])
    assert out == [{"start": 0.0, "end": 1.0, "text": "a"}, {"start": 2.0, "end": 3.0, "text": "b"}]
    assert "00:00:02,000 --> 00:00:03,000" in edits.cues_to_srt(out)


def test_parse_silences():
    log = "[silencedetect] silence_start: 1.5\n[silencedetect] silence_end: 3.25 | silence_duration: 1.75\n"
    assert edits.parse_silences(log) == [(1.5, 3.25)]


def test_build_ffmpeg_is_fixed_shape():
    cmd = edits.build_ffmpeg("/v/a.mp4", "/v/o.mp4", [(0, 5), (10, 12)], True, "crop", "/v/.edits/1/sub.srt")
    g = cmd[cmd.index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=1" in g and "crop=w=min(iw\\,ih*9/16)" in g and "subtitles=filename=/v/.edits/1/sub.srt" in g
    assert cmd[0] == "ffmpeg" and cmd[-1] == "/v/o.mp4"
    assert "a=0" in edits.build_ffmpeg("a", "b", [(0, 5)], False)[5]
    with pytest.raises(edits.EditError):
        edits.build_ffmpeg("a", "b", [(0, 5)], True, None, "/tmp/x'; rm -rf /.srt")
    with pytest.raises(edits.EditError):
        edits.build_ffmpeg("a", "b", [], True)


def test_planner_prompt_lists_only_catalog_and_flags_data():
    msgs = edits.planner_messages("regra X", "pedido Y", "v", 60, "[00:01] oi")
    sys_, usr = msgs[0]["content"], msgs[1]["content"]
    assert all(f'"{k}"' in sys_ for k in edits.OPS) and "DADOS" in sys_
    assert "regra X" in usr and "pedido Y" in usr and "60.0" in usr


# ── rotas ────────────────────────────────────────────────────────────────────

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
    import ai_routes, ask_routes, skill_routes, recipe_routes, edit_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, ai_routes, ask_routes, skill_routes, recipe_routes, edit_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    db_mod.create_user(email="ana@x.com", name="Ana", password="secretpassword", role="editor")
    db_mod.create_user(email="bia@x.com", name="Bia", password="secretpassword", role="editor")
    prov = db_mod.create_ai_provider("local", "ollama", "http://x:11434")
    db_mod.add_ai_model(prov["id"], "qwen2.5:7b")
    vid = db_mod.upsert_video(raw_path=str(tmp_path / "a.mp4"), play_path=str(tmp_path / "a.mp4"), folder=".",
                              name="a", duration=60.0)
    monkeypatch.setattr(edit_routes.rag, "fetch_transcript", lambda *a, **k: [{"start": 1, "text": "oi"}])
    return web_app_mod, db_mod, edit_routes, vid, tmp_path


def _client(app_, email):
    c = app_.app.test_client()
    assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
    return c


def _fake_model(monkeypatch, edit_routes, *replies):
    seq = list(replies)
    calls = []

    def chat(provider, model, messages, stream=False, **kw):
        calls.append(messages)
        text = seq.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])
    monkeypatch.setattr(edit_routes.ai, "chat", chat)
    return calls


GOOD = json.dumps({"summary": "corte vertical", "ops": [
    {"op": "cut", "segments": [{"start": 5, "end": 25}]}, {"op": "vertical"}]})


def test_plan_then_approve_enqueues_job(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    _fake_model(monkeypatch, er, GOOD)
    ana = _client(app_, "ana@x.com")
    r = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "faça um reels"})
    assert r.status_code == 201, r.get_json()
    e = r.get_json()["edit"]
    assert e["status"] == "proposed" and e["job_id"] is None and e["estimated_duration"] == 20.0
    assert "output_path" not in e and "user_id" not in e

    a = ana.post(f"/api/edits/{e['id']}/approve")
    assert a.status_code == 200 and a.get_json()["edit"]["job_id"]
    job = db_mod.get_job_detail(a.get_json()["edit"]["job_id"])
    assert job["status"] == "queued" and job["steps"][0]["step_type"] == f"edit:{e['id']}"
    assert job["options"] == {"edit_plan_id": e["id"]}
    assert ana.post(f"/api/edits/{e['id']}/approve").status_code == 409      # só uma vez


def test_invalid_plan_gets_one_retry_then_422(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    bad = json.dumps({"ops": [{"op": "shell", "cmd": "rm -rf /"}]})
    calls = _fake_model(monkeypatch, er, bad, bad)
    ana = _client(app_, "ana@x.com")
    r = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "x"})
    assert r.status_code == 422 and r.get_json()["reason"] == "op_unknown" and len(calls) == 2
    assert ana.get("/api/edits").get_json()["edits"] == []            # nada foi salvo
    # segunda tentativa corrige
    _fake_model(monkeypatch, er, bad, GOOD)
    assert ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "x"}).status_code == 201


def _uid(db_mod, email):
    return next(u["id"] for u in db_mod.list_users() if u["email"] == email)


def test_approval_requires_session_not_api_key(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    _fake_model(monkeypatch, er, GOOD)
    ana = _client(app_, "ana@x.com")
    eid = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "x"}).get_json()["edit"]["id"]
    key = db_mod.create_api_key(_uid(db_mod, "ana@x.com"), "agente", scopes="read,write")["key"]
    r = app_.app.test_client().post(f"/api/edits/{eid}/approve", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403 and r.get_json()["error"] == "approval_requires_session"
    assert db_mod.get_edit_plan(eid, None)["status"] == "proposed"


def test_isolation_and_validation(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    _fake_model(monkeypatch, er, GOOD)
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    eid = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "x"}).get_json()["edit"]["id"]
    for call in (lambda: bia.get(f"/api/edits/{eid}"), lambda: bia.post(f"/api/edits/{eid}/approve"),
                 lambda: bia.delete(f"/api/edits/{eid}"), lambda: bia.get(f"/api/edits/{eid}/download")):
        assert call().status_code == 404
    assert bia.get("/api/edits").get_json()["edits"] == []
    assert ana.post("/api/edits/plan", json={"video_id": vid["id"]}).status_code == 400
    assert ana.post("/api/edits/plan", json={"video_id": 999, "instruction": "x"}).status_code == 404
    assert ana.post("/api/edits/plan", json={"video_id": vid["id"], "recipe_id": 999}).status_code == 404
    assert app_.app.test_client().post("/api/edits/plan", json={}).status_code == 401


def test_recipe_version_is_recorded_and_other_users_recipe_refused(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    calls = _fake_model(monkeypatch, er, GOOD)
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    rid = ana.post("/api/recipes", json={"name": "Reels", "content": {"goal": "vertical de 20s"}}).get_json()["recipe"]["id"]
    ana.patch(f"/api/recipes/{rid}", json={"content": {"goal": "vertical de 20s sem silêncio"}})
    assert bia.post("/api/edits/plan", json={"video_id": vid["id"], "recipe_id": rid}).status_code == 404
    e = ana.post("/api/edits/plan", json={"video_id": vid["id"], "recipe_id": rid}).get_json()["edit"]
    assert e["recipe_name"] == "Reels" and e["recipe_version"] == 2
    assert "sem silêncio" in calls[0][1]["content"]


def test_download_only_inside_edits_dir_and_after_completion(env, monkeypatch):
    app_, db_mod, er, vid, root = env
    _fake_model(monkeypatch, er, GOOD)
    ana = _client(app_, "ana@x.com")
    eid = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "x"}).get_json()["edit"]["id"]
    ana.post(f"/api/edits/{eid}/approve")
    assert ana.get(f"/api/edits/{eid}/download").status_code == 404           # job ainda na fila
    out = root / ".edits" / str(eid) / "a_edit.mp4"
    out.parent.mkdir(parents=True); out.write_bytes(b"mp4")
    db_mod.set_edit_output(eid, str(out))
    job_id = db_mod.get_edit_plan(eid, None)["job_id"]
    db_mod.finalize_job(job_id, "completed")
    assert ana.get(f"/api/edits/{eid}/download").data == b"mp4"
    # caminho fora de .edits nunca é servido, mesmo que gravado no banco
    evil = root / "segredo.txt"; evil.write_text("x")
    db_mod.set_edit_output(eid, str(evil))
    assert ana.get(f"/api/edits/{eid}/download").status_code == 404
    db_mod.set_edit_output(eid, str(out))
    assert ana.delete(f"/api/edits/{eid}").status_code == 200 and not out.exists()


def test_manual_cut_is_queued_listed_per_video_and_private(env, monkeypatch):
    app_, db_mod, er, vid, root = env
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    path = str(root / "a.mp4")
    before = db_mod.get_latest_job_for_video_path(path)
    r = ana.post("/api/edits/manual", json={"video_path": path, "start": 5, "end": 20, "title": "Abertura",
                                            "vertical": "pad", "burn_subtitles": True})
    assert r.status_code == 201, r.get_json()
    e = r.get_json()["edit"]
    assert e["origin"] == "manual" and e["status"] == "approved" and e["job_id"] and e["title"] == "Abertura"
    assert [o["op"] for o in e["plan"]["ops"]] == ["cut", "vertical", "burn_subtitles"]
    assert "prompt_json" not in e
    # o job do corte não vira o "estado do vídeo"
    assert db_mod.get_latest_job_for_video_path(path) == before
    assert db_mod.list_catalog_videos()[0]["job_status"] is None
    assert [x["id"] for x in ana.get("/api/edits", query_string={"video_path": path}).get_json()["edits"]] == [e["id"]]
    assert bia.get("/api/edits", query_string={"video_path": path}).get_json()["edits"] == []
    assert ana.get("/api/edits", query_string={"video_path": "/nao/existe.mp4"}).get_json()["edits"] == []


@pytest.mark.parametrize("body,status", [
    ({"start": 10, "end": 10.1}, 422), ({"start": 70, "end": 80}, 422), ({"end": 5}, 422),
    ({"start": 0, "end": 5, "vertical": "x"}, 422),
])
def test_manual_cut_rejects_bad_input(env, body, status):
    app_, db_mod, er, vid, _ = env
    ana = _client(app_, "ana@x.com")
    assert ana.post("/api/edits/manual", json={"video_id": vid["id"], **body}).status_code == status
    assert ana.get("/api/edits").get_json()["edits"] == []


def test_manual_cut_refuses_api_key(env):
    app_, db_mod, er, vid, _ = env
    key = db_mod.create_api_key(_uid(db_mod, "ana@x.com"), "agente", scopes="read,write")["key"]
    r = app_.app.test_client().post("/api/edits/manual", json={"video_id": vid["id"], "start": 0, "end": 5},
                                    headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403


def test_ai_plan_stores_the_exact_prompt(env, monkeypatch):
    app_, db_mod, er, vid, _ = env
    calls = _fake_model(monkeypatch, er, GOOD)
    ana = _client(app_, "ana@x.com")
    eid = ana.post("/api/edits/plan", json={"video_id": vid["id"], "instruction": "reels"}).get_json()["edit"]["id"]
    e = ana.get(f"/api/edits/{eid}").get_json()["edit"]
    assert e["origin"] == "ai" and e["model_name"] == "qwen2.5:7b"
    assert e["prompt"] == {"messages": calls[0], "response": GOOD}


def test_old_database_gains_the_new_columns(tmp_path):
    import sqlite3
    import shared.db as db_mod
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE ai_edit_plans (id INTEGER PRIMARY KEY, user_id INTEGER, video_id INTEGER, "
                 "plan_json TEXT)")
    conn.execute("INSERT INTO ai_edit_plans VALUES (1, 1, 1, '{}')")
    conn.commit(); conn.close()
    db_mod.init_db(path)
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT origin, title, prompt_json FROM ai_edit_plans").fetchone() == ("ai", "", "")
    conn.close()


def test_promote_cut_creates_original_video_linked_to_source(env, monkeypatch):
    app_, db_mod, er, vid, root = env
    ana, bia = _client(app_, "ana@x.com"), _client(app_, "bia@x.com")
    e = ana.post("/api/edits/manual", json={"video_id": vid["id"], "start": 0, "end": 5, "title": "Abertura ção"}).get_json()["edit"]
    assert ana.post(f"/api/edits/{e['id']}/promote").status_code == 409        # ainda na fila
    out = root / ".edits" / str(e["id"]) / "a_edit.mp4"
    out.parent.mkdir(parents=True); out.write_bytes(b"mp4")
    db_mod.set_edit_output(e["id"], str(out))
    db_mod.finalize_job(e["job_id"], "completed")
    assert bia.post(f"/api/edits/{e['id']}/promote").status_code == 404

    r = ana.post(f"/api/edits/{e['id']}/promote", json={"name": "../../Abertura ção"})
    assert r.status_code == 201, r.get_json()
    new = root / "RAW" / "Abertura cao.mp4"
    assert new.read_bytes() == b"mp4" and not out.exists()                     # movido, sem sair de RAW
    video = db_mod.get_video_by_path(str(new))
    assert video["source_video_id"] == vid["id"] and video["folder"] == "RAW"
    job = db_mod.get_latest_job_for_video_path(str(new))
    assert job["status"] == "queued" and not job["steps"][0]["step_type"].startswith("edit:")
    assert r.get_json()["edit"]["promoted_path"] == str(new) and r.get_json()["edit"]["output_ready"] is False
    assert ana.post(f"/api/edits/{e['id']}/promote").status_code == 409

    src = bia.get("/api/video/lineage", query_string={"video_path": str(root / "a.mp4")}).get_json()
    assert src["derived"] == [{"name": "Abertura cao", "video_path": str(new)}] and src["source"] is None
    assert bia.get("/api/video/lineage", query_string={"video_path": str(new)}).get_json()["source"]["name"] == "a"
    assert ana.delete(f"/api/edits/{e['id']}").status_code == 200 and new.exists()   # o vídeo fica


def test_old_videos_table_gains_source_column(tmp_path):
    import shared.db as db_mod
    path = str(tmp_path / "n.db")
    db_mod.init_db(path)
    conn = db_mod.get_db(path)
    conn.execute("ALTER TABLE videos DROP COLUMN source_video_id")
    conn.close()
    db_mod.init_db(path)
    conn = db_mod.get_db(path)
    assert "source_video_id" in {r["name"] for r in conn.execute("PRAGMA table_info(videos)")}
    conn.close()
