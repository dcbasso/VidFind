"""Downloader: link validation, API, isolation, cookies and the worker cycle (simulated yt-dlp, no network)."""

from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (REPO_ROOT, REPO_ROOT / "web", REPO_ROOT / "downloader"):
    sys.path.insert(0, str(p))

URL = "https://www.youtube.com/watch?v=abc"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path / "videos"))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "videos").mkdir()
    import shared.db as db_mod
    import shared.media as media_mod
    import shared.downloads as dl_mod
    import ai_routes, ask_routes, download_routes, edit_routes, profile_routes, recipe_routes, skill_routes
    import app as web_app_mod
    import downloader as worker
    for m in (db_mod, media_mod, dl_mod, ai_routes, ask_routes, download_routes, edit_routes, profile_routes,
              recipe_routes, skill_routes, web_app_mod, worker):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    monkeypatch.setattr(worker, "MIN_FREE_BYTES", 0)
    db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    for e in ("ana", "bia"):
        db_mod.create_user(email=f"{e}@x.com", name=e, password="secretpassword", role="editor")

    def client(email):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": email, "password": "secretpassword"}).status_code == 200
        return c

    return client, db_mod, dl_mod, worker, tmp_path


@pytest.mark.parametrize("url", [
    "ftp://youtube.com/x", "file:///etc/passwd", "youtube.com/x", "--exec=id", "https://u:p@youtube.com/x",
    "http://meilisearch:7700/", "http://localhost/", "http://127.0.0.1/", "http://127.1/", "http://2130706433/",
    "http://0x7f.0x1/", "http://[::1]/", "http://192.168.0.1/", "http://nas.local/", "https://a.com:99999/", "https://a.com/\nx", "",
])
def test_rejects_bad_urls(env, url):
    dl = env[2]
    with pytest.raises(dl.DownloadError):
        dl.clean_url(url)


@pytest.mark.parametrize("url", [URL, "https://www.instagram.com/reel/abc/", "https://vm.tiktok.com/xyz/"])
def test_accepts_public_urls(env, url):
    assert env[2].clean_url(url) == url


def test_api_create_list_isolation(env):
    client, *_ = env
    ana, bia = client("ana@x.com"), client("bia@x.com")
    r = ana.post("/api/downloads", json={"urls": [URL, URL], "folder": "../../etc/Curso", "quality": "720"})
    assert r.status_code == 201 and r.get_json()["created"] == 1
    d = r.get_json()["downloads"][0]
    assert (d["options"]["resolutions"], d["options"]["extra_langs"], d["options"]["timebox_interval"]) == ([], [], 10)
    assert d["options"]["folder"] == "etc/Curso" and "user_id" not in d
    assert ana.post("/api/downloads", json={"urls": [URL]}).get_json()["created"] == 0
    assert bia.get("/api/downloads").get_json()["downloads"] == []
    for call in (bia.get, bia.delete):
        assert call(f"/api/downloads/{d['id']}").status_code == 404
    assert bia.post(f"/api/downloads/{d['id']}/cancel").status_code == 404
    assert ana.delete(f"/api/downloads/{d['id']}").status_code == 409
    assert ana.post(f"/api/downloads/{d['id']}/cancel").get_json()["download"]["status"] == "canceled"
    assert ana.post(f"/api/downloads/{d['id']}/retry").get_json()["download"]["status"] == "queued"
    ana.post(f"/api/downloads/{d['id']}/cancel")
    assert ana.delete(f"/api/downloads/{d['id']}").status_code == 200


def test_api_validation_and_auth(env):
    client, *_ = env
    ana = client("ana@x.com")
    for body, err in (({}, "urls_required"), ({"urls": ["http://meilisearch:7700"]}, "url_not_allowed"),
                      ({"urls": [URL], "quality": "8k"}, "quality_invalid"),
                      ({"urls": [URL], "resolutions": ["8k"]}, "resolution_invalid"),
                      ({"urls": [URL], "extra_langs": ["xx"]}, "lang_invalid"),
                      ({"urls": [URL], "timebox_interval": "x"}, "interval_invalid"),
                      ({"urls": [f"{URL}{i}" for i in range(21)]}, "too_many_urls")):
        r = ana.post("/api/downloads", json=body)
        assert (r.status_code, r.get_json()["error"]) == (400, err)
    import app
    assert app.app.test_client().get("/api/downloads").status_code == 401


def test_cookies_admin_only_and_never_exposed(env):
    client, _, dl, *_ = env
    text = "# Netscape HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tS3GREDO\n"
    assert client("ana@x.com").put("/api/downloads/cookies", json={"cookies": text}).status_code == 403
    root = client("root@x.com")
    assert root.put("/api/downloads/cookies", json={"cookies": "nada"}).get_json()["error"] == "cookies_invalid"
    r = root.put("/api/downloads/cookies", json={"cookies": text})
    assert r.get_json() == {"configured": True, "domains": ["instagram.com"]}
    assert "S3GREDO" not in root.get("/api/downloads/cookies").get_data(as_text=True)
    assert dl.cookies_path().stat().st_mode & 0o777 == 0o600
    root.put("/api/downloads/cookies", json={"cookies": "lixo"})
    assert dl.cookies_status()["configured"]       # an invalid upload does not erase what works
    assert root.delete("/api/downloads/cookies").get_json()["configured"] is False


def test_command_is_safe(env):
    dl = env[2]
    cmd = dl.build_command(URL, {"quality": "720"}, "/w")
    assert cmd[-2:] == ["--", URL] and "--ignore-config" in cmd and "default,-generic" in cmd
    assert "--no-playlist" in cmd and cmd[cmd.index("--playlist-items") + 1] == "1"
    assert "--yes-playlist" in dl.build_command(URL, {"all_items": True}, "/w")


@pytest.mark.parametrize("msg,code", [
    ("[Instagram] x: Requested content is not available, rate-limit reached or login required", "login_required"),
    ("HTTP Error 429: Too Many Requests", "rate_limited"),
    ("[youtube] x: Sign in to confirm you're not a bot. Use --cookies", "login_required"),
    ("Unsupported URL: https://a.com", "unsupported_url"),
    ("[youtube] x: Video unavailable", "unavailable"),
    ("algo estranho", "failed"),
])
def test_classify(env, msg, code):
    assert env[2].classify_error(msg) == code


def _fake(monkeypatch, worker, script):
    """Replaces yt-dlp with a Python script that receives the working folder."""
    monkeypatch.setattr(worker, "build_command",
                        lambda url, opts, work, cookies=None, size="": [sys.executable, "-u", "-c", script, work])


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")
def test_worker_downloads_and_enqueues(env, monkeypatch):
    client, db, _, worker, tmp = env
    src = tmp / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=320x240", str(src)], check=True)
    _fake(monkeypatch, worker, f"""
import shutil, sys
print('@T|Youtube|Receita de pão')
print('@P|50|100|NA|1000')
print('@F|/etc/passwd')
dst = sys.argv[1] + '/Receita de pão-abc.mp4'
shutil.copy({str(src)!r}, dst); print('@F|' + dst)
""")
    ana = client("ana@x.com")
    did = ana.post("/api/downloads", json={"urls": [URL], "folder": "Curso", "generate_scenes": False,
                                              "resolutions": ["720p", "4k"], "extra_langs": ["en", "pt-BR"],
                                              "timebox_interval": 4}).get_json()["downloads"][0]["id"]
    worker.process(db.claim_next_download())
    d = ana.get(f"/api/downloads/{did}").get_json()["download"]
    assert (d["status"], d["title"], d["site"], d["progress_pct"]) == ("completed", "Receita de pão", "Youtube", 100)
    dest = tmp / "videos" / "RAW" / "Curso" / "Receita de pao-abc.mp4"
    assert dest.is_file() and [v["play_path"] for v in d["videos"]] == [str(dest)]
    job = db.get_latest_job_for_video_path(str(dest))
    # 4k is left out: the original is smaller. "en" is the default primary language, so only "pt-BR" is a translation
    assert [s["step_type"] for s in job["steps"]] == ["transcode:720p", "subtitle:en", "translate_sub:pt-BR"]
    assert job["options"]["timebox_interval"] == 4
    seen = lambda: ana.get(f"/api/downloads/{did}").get_json()["download"]["videos"][0]["job"]
    assert seen() == {"id": job["id"], "status": "queued", "progress_pct": 0.0, "step": "transcode:720p", "indexed": False}
    db.update_step(job["steps"][0]["id"], status="completed", progress_pct=100.0)
    assert seen()["step"] == "subtitle:en"
    db.create_job(video_id=d["videos"][0]["id"], created_by=None, options={"edit_plan_id": 1})
    assert seen()["id"] == job["id"]          # an edit job does not change the download state
    assert not (tmp / "videos" / ".downloads" / str(did)).exists()


def test_worker_failure_and_missing_video(env, monkeypatch):
    client, db, _, worker, _ = env
    ana = client("ana@x.com")
    for script, code in (("print('ERROR: [x] 1: login required'); raise SystemExit(1)", "login_required"), ("pass", "no_video")):
        did = ana.post("/api/downloads", json={"urls": [URL]}).get_json()["downloads"][0]["id"]
        _fake(monkeypatch, worker, script)
        worker.process(db.claim_next_download())
        d = ana.get(f"/api/downloads/{did}").get_json()["download"]
        assert (d["status"], d["error_code"]) == ("failed", code)


def test_worker_refuses_domain_pointing_to_local_network(env, monkeypatch):
    client, db, dl, worker, _ = env
    ana = client("ana@x.com")
    monkeypatch.setattr(worker, "run_ytdlp", lambda *a: pytest.fail("não deveria baixar"))
    for ip in ("192.168.3.10", "127.0.0.1", "fd00::1", "fe80::1%eth0"):
        monkeypatch.setattr(dl.socket, "getaddrinfo", lambda *a, ip=ip: [(2, 1, 6, "", ("8.8.8.8", 0)), (2, 1, 6, "", (ip, 0))])
        did = ana.post("/api/downloads", json={"urls": [URL]}).get_json()["downloads"][0]["id"]
        worker.process(db.claim_next_download())
        assert ana.get(f"/api/downloads/{did}").get_json()["download"]["error_code"] == "url_not_allowed"


def test_worker_cancel_kills_process(env, monkeypatch):
    client, db, _, worker, tmp = env
    ana = client("ana@x.com")
    did = ana.post("/api/downloads", json={"urls": [URL]}).get_json()["downloads"][0]["id"]
    _fake(monkeypatch, worker, "import time; time.sleep(60)")
    t = threading.Thread(target=worker.process, args=(db.claim_next_download(),))
    started = time.monotonic()
    t.start()
    ana.post(f"/api/downloads/{did}/cancel")
    t.join(15)
    assert not t.is_alive() and time.monotonic() - started < 15
    assert ana.get(f"/api/downloads/{did}").get_json()["download"]["status"] == "canceled"
    assert not (tmp / "videos" / ".downloads" / str(did)).exists()


def test_requeue_after_restart(env):
    client, db, *_ = env
    client("ana@x.com").post("/api/downloads", json={"urls": [URL]})
    db.claim_next_download()
    assert db.claim_next_download() is None
    assert db.requeue_running_downloads() == 1 and db.claim_next_download()
