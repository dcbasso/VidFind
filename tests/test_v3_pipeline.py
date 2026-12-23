"""Automated test suite for VidFind v3.0 (auth, API keys, uploads, Samba inbox, resumable queue)."""

from __future__ import annotations

import os
import sys
import time
import importlib
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))


@pytest.fixture()
def env_app(tmp_path, monkeypatch):
    db_file = tmp_path / "vidfind.db"
    videos_dir = tmp_path / "videos"
    srt_dir = tmp_path / "srt"
    videos_dir.mkdir()
    srt_dir.mkdir()

    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("VIDEOS_PATH", str(videos_dir))
    monkeypatch.setenv("SRT_PATH", str(srt_dir))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    import shared.db as db_mod
    import app as web_app_mod

    importlib.reload(db_mod)
    importlib.reload(web_app_mod)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, videos_dir


def test_auth_setup_rbac_and_api_keys(env_app):
    web_app, db, _ = env_app
    client = web_app.app.test_client()

    # Unauthenticated requests are blocked
    assert client.get("/").status_code == 302
    assert client.get("/api/videos").status_code == 401
    assert client.get("/api/health").status_code == 200

    # First-run setup creates admin
    st = client.get("/api/auth/status").get_json()
    assert st["needs_setup"] is True
    r = client.post("/api/auth/setup", json={
        "email": "admin@vidfind.local",
        "name": "Admin",
        "password": "secretpassword",
    })
    assert r.status_code == 201
    assert r.get_json()["user"]["role"] == "admin"

    # Second setup attempt fails
    assert client.post("/api/auth/setup", json={
        "email": "other@vidfind.local", "password": "secretpassword"
    }).status_code == 400

    # Admin creates an editor user
    r = client.post("/api/users", json={
        "email": "editor@vidfind.local",
        "name": "Editor One",
        "password": "editorpassword",
        "role": "editor",
    })
    assert r.status_code == 201

    # Admin creates a read-only API key (for AI agents)
    kr = client.post("/api/keys", json={"name": "Claude Agent", "scopes": "read"})
    assert kr.status_code == 201
    raw_key = kr.get_json()["api_key"]["key"]
    key_id = kr.get_json()["api_key"]["id"]
    assert raw_key.startswith("vf_")

    # Logout and authenticate via Bearer token
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401

    headers = {"Authorization": f"Bearer {raw_key}"}
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.get_json()["user"]["auth_type"] == "api_key"

    # OpenAPI spec accessible with Bearer token
    oa = client.get("/api/openapi.json", headers=headers)
    assert oa.status_code == 200
    assert oa.get_json()["openapi"] == "3.1.0"

    # Read-only API key cannot initiate uploads (write scope required)
    up = client.post("/api/uploads/init", headers=headers, json={
        "filename": "test.mp4", "total_size": 100
    })
    assert up.status_code == 403

    # Login as editor: cannot manage users or global settings
    assert client.post("/api/auth/login", json={
        "email": "editor@vidfind.local", "password": "editorpassword"
    }).status_code == 200
    assert client.get("/api/users").status_code == 403
    assert client.patch("/api/settings", json={"default_timebox_interval": 5}).status_code == 403
    assert client.get("/api/settings").status_code == 200

    # Login back as admin, revoke API key, verify Bearer token now fails
    client.post("/api/auth/login", json={
        "email": "admin@vidfind.local", "password": "secretpassword"
    })
    assert client.delete(f"/api/keys/{key_id}").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_chunked_upload_and_multi_lang_job_creation(env_app):
    web_app, db, videos_dir = env_app
    client = web_app.app.test_client()
    client.post("/api/auth/setup", json={
        "email": "admin@vidfind.local", "name": "Admin", "password": "secretpassword"
    })

    payload = b"0123456789" * 40000  # ~400 KB
    chunk_size = 256 * 1024
    init_res = client.post("/api/uploads/init", json={
        "filename": "entrevista.mp4",
        "folder": "Campanha2026",
        "total_size": len(payload),
        "chunk_size": chunk_size,
    })
    assert init_res.status_code == 201
    up = init_res.get_json()["upload"]
    assert up["total_chunks"] == 2

    # Send chunks out-of-order (simulating resume)
    r2 = client.patch(f"/api/uploads/{up['id']}/chunk?index=1", data=payload[chunk_size:])
    assert r2.status_code == 200
    r1 = client.patch(f"/api/uploads/{up['id']}/chunk?index=0", data=payload[:chunk_size])
    assert r1.status_code == 200

    comp = client.post(f"/api/uploads/{up['id']}/complete")
    assert comp.status_code == 200
    comp_data = comp.get_json()
    vid = comp_data["video"]
    raw_file = Path(vid["raw_path"])
    assert raw_file.exists()
    assert raw_file.read_bytes() == payload
    assert "RAW/Campanha2026" in vid["folder"]

    # Create job with primary_lang + extra_langs + custom 4s interval + high priority
    jr = client.post("/api/jobs", json={
        "video_id": vid["id"],
        "primary_lang": "pt-BR",
        "extra_langs": ["en", "es"],
        "resolutions": ["1080p", "720p"],
        "generate_subtitles": True,
        "generate_scenes": True,
        "timebox_interval": 4,
        "priority": 10,
    })
    assert jr.status_code == 201
    job = jr.get_json()["job"]
    step_types = [s["step_type"] for s in job["steps"]]
    assert step_types == [
        "transcode:720p",
        "transcode:1080p",
        "subtitle:pt-BR",
        "translate_sub:en",
        "translate_sub:es",
        "scenes:pt-BR",
        "translate_scenes:en",
        "translate_scenes:es",
    ]
    assert job["options"]["timebox_interval"] == 4


def test_samba_inbox_import_and_stability(env_app):
    web_app, db, videos_dir = env_app
    client = web_app.app.test_client()
    client.post("/api/auth/setup", json={
        "email": "admin@vidfind.local", "name": "Admin", "password": "secretpassword"
    })

    inbox_dir = videos_dir / "_inbox" / "EventoA"
    inbox_dir.mkdir(parents=True)
    clip = inbox_dir / "palestra.mov"
    clip.write_bytes(b"fake mov bytes")
    # Set mtime 30 seconds in the past so it is marked 'ready'
    old_ts = time.time() - 30
    os.utime(clip, (old_ts, old_ts))

    listing = client.get("/api/inbox").get_json()
    assert len(listing["files"]) == 1
    assert listing["files"][0]["status"] == "ready"
    assert listing["files"][0]["rel_path"] == "EventoA/palestra.mov"

    imp = client.post("/api/inbox/import", json={
        "files": ["EventoA/palestra.mov"],
        "primary_lang": "en",
        "extra_langs": ["pt-BR"],
        "resolutions": ["720p"],
        "timebox_interval": 6,
        "priority": 5,
    })
    assert imp.status_code == 201
    jobs = imp.get_json()["jobs"]
    assert len(jobs) == 1
    assert not clip.exists()
    assert (videos_dir / "RAW" / "EventoA" / "palestra.mov").exists()


def test_queue_priority_pause_resume_cancel_and_crash_recovery(env_app):
    web_app, db, videos_dir = env_app
    v1 = db.upsert_video(raw_path=str(videos_dir / "RAW/a.mp4"), name="a", folder="RAW")
    v2 = db.upsert_video(raw_path=str(videos_dir / "RAW/b.mp4"), name="b", folder="RAW")

    j_low = db.create_job(video_id=v1["id"], created_by=None, options={"generate_subtitles": False, "generate_scenes": True}, priority=1)
    j_high = db.create_job(video_id=v2["id"], created_by=None, options={"generate_subtitles": False, "generate_scenes": True}, priority=10)

    # Atomic claim picks higher priority first and respects max_concurrent=1
    claimed = db.claim_next_job("worker-1", max_concurrent=1)
    assert claimed["id"] == j_high["id"]
    assert db.claim_next_job("worker-2", max_concurrent=1) is None

    # Save frame checkpoint then pause -> resume preserves checkpoint
    step = claimed["steps"][0]
    db.update_step(step["id"], status="running", progress_pct=40.0, checkpoint={"last_frame_sec": 40, "done": 4, "total": 10})
    db.control_job(claimed["id"], "pause")
    assert db.get_job_status(claimed["id"]) == "paused"
    db.finalize_job(claimed["id"], "paused")

    resumed = db.control_job(claimed["id"], "resume")
    assert resumed["status"] == "queued"
    assert resumed["steps"][0]["checkpoint"]["last_frame_sec"] == 40

    # Claim again and simulate power-loss (stale heartbeat)
    claimed2 = db.claim_next_job("worker-1", max_concurrent=1)
    assert claimed2["id"] == j_high["id"]
    db.update_step(step["id"], status="running", progress_pct=70.0, checkpoint={"last_frame_sec": 70, "done": 7, "total": 10})

    stale_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = db.get_db()
    conn.execute("UPDATE jobs SET heartbeat_at = ? WHERE id = ?", (stale_time, claimed2["id"]))
    conn.close()

    recovered = db.recover_stale_jobs(stale_seconds=60)
    assert recovered == 1
    after_rec = db.get_job_detail(claimed2["id"])
    assert after_rec["status"] == "queued"
    assert after_rec["steps"][0]["status"] == "pending"
    assert after_rec["steps"][0]["checkpoint"]["last_frame_sec"] == 70

    # Cancel keeps video in catalog and allows retry
    db.control_job(j_low["id"], "cancel")
    assert db.get_job_detail(j_low["id"])["status"] == "canceled"
    assert db.get_video_by_id(v1["id"]) is not None
    retried = db.control_job(j_low["id"], "retry")
    assert retried["status"] == "queued"
