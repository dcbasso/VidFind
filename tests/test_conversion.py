"""Conversion profiles: validation, isolation, copy into the job and conversion with real ffmpeg."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("meilisearch")
REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (REPO_ROOT, REPO_ROOT / "web", REPO_ROOT / "indexer"):
    sys.path.insert(0, str(p))
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path / "videos"))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_OUTPUT_PATH", str(tmp_path / "srt"))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "videos" / "RAW" / "Curso").mkdir(parents=True)
    import shared.db as db_mod
    import shared.media as media_mod
    import shared.downloads as dl_mod
    import ai_routes, ask_routes, conversion_routes, download_routes, edit_routes, profile_routes, recipe_routes, skill_routes
    import app as web_app_mod
    import indexer as idx
    for m in (db_mod, media_mod, dl_mod, ai_routes, ask_routes, conversion_routes, download_routes, edit_routes,
              profile_routes, recipe_routes, skill_routes, web_app_mod, idx):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    for e in ("ana", "bia"):
        db_mod.create_user(email=f"{e}@x.com", name=e, password="secretpassword", role="editor")

    def client(name):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": f"{name}@x.com", "password": "secretpassword"}).status_code == 200
        return c

    return client, db_mod, idx, tmp_path / "videos"


def _ids(c):
    return {p["name"]: p["id"] for p in c.get("/api/conversion-profiles").get_json()["profiles"]}


def _make(path: Path, size="640x360", codec="libx264", secs=2):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:r=50:d={secs}", "-f", "lavfi",
                    "-i", f"sine=d={secs}", "-c:v", codec, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                          "stream=codec_name,codec_tag_string,height,avg_frame_rate", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"][0]


def _video(db, path, **kw):
    return db.upsert_video(raw_path=str(path), folder="RAW/Curso", name=path.stem, duration=2.0, **kw)


def _run(c, db, idx, vid, names, **body):
    ids = _ids(c)
    r = c.post("/api/jobs", json={"video_id": vid["id"], "profile_ids": [ids[n] for n in names],
                                  "generate_subtitles": False, "generate_scenes": False, **body})
    assert r.status_code == 201, r.get_json()
    if r.get_json()["job"]["status"] == "queued":
        idx.execute_job(db.claim_next_job("w1"), None, None, "w1")
    return db.get_job_detail(r.get_json()["job"]["id"])


def test_profiles_crud_and_isolation(env):
    client, *_ = env
    ana, bia = client("ana"), client("bia")
    d = ana.get("/api/conversion-profiles").get_json()
    assert [p["name"] for p in d["profiles"]] == ["Web 720p", "Web 1080p", "Web 4K", "H.265 1080p"]
    assert d["default_ids"] == [d["profiles"][0]["id"]] and all(p["system"] for p in d["profiles"])
    r = ana.post("/api/conversion-profiles", json={"name": "Arquivo", "spec": {"codec": "h265", "crf": 24, "token": "720p", "x": "-y"}})
    p = r.get_json()["profile"]
    assert r.status_code == 201 and set(p["spec"]) == {"codec", "height", "quality", "speed", "fps", "audio_kbps", "crf", "device"}
    url = f"/api/conversion-profiles/{p['id']}"
    assert "Arquivo" not in _ids(bia)
    assert [bia.patch(url, json={"name": "x"}).status_code, bia.delete(url).status_code, bia.post(url + "/duplicate").status_code] == [404] * 3
    assert ana.patch(url, json={"spec": {"height": 480}}).get_json()["profile"]["spec"] == {**p["spec"], "height": 480}
    system = f"/api/conversion-profiles/{d['profiles'][0]['id']}"
    assert ana.patch(system, json={"name": "x"}).status_code == 403 and ana.delete(system).status_code == 403
    copy = ana.post(system + "/duplicate").get_json()["profile"]
    assert copy["system"] is False and "token" not in copy["spec"]
    assert ana.delete(url).status_code == 200 and "Arquivo" not in _ids(ana)


@pytest.mark.parametrize("spec,err", [
    ("x", "spec_invalid"), ({"codec": "copy; rm -rf /"}, "codec_invalid"), ({"height": 999}, "height_invalid"),
    ({"crf": 10}, "crf_invalid"), ({"crf": "20"}, "crf_invalid"), ({"crf": True}, "crf_invalid"), ({"speed": "placebo"}, "speed_invalid"),
    ({"fps": True}, "fps_invalid"), ({"audio_kbps": 1}, "audio_kbps_invalid"), ({"quality": []}, "quality_invalid"),
])
def test_spec_is_a_closed_list(env, spec, err):
    r = env[0]("ana").post("/api/conversion-profiles", json={"name": "n", "spec": spec})
    assert (r.status_code, r.get_json()["error"]) == (400, err)


def test_job_keeps_a_copy_with_one_step_per_profile(env):
    client, db, _, root = env
    ana, bia = client("ana"), client("bia")
    vid = _video(db, root / "RAW/Curso/a.mp4")
    mine = ana.post("/api/conversion-profiles", json={"name": "Meu", "spec": {"codec": "h265", "height": 480}}).get_json()["profile"]
    ids = _ids(ana)
    job = ana.post("/api/jobs", json={"video_id": vid["id"], "profile_ids": [mine["id"], ids["Web 1080p"], ids["Web 720p"]]}).get_json()["job"]
    assert [s["label"] for s in job["steps"]][:3] == [f"Convertendo vídeo ({n})" for n in ("Web 720p", "Web 1080p", "Meu")]
    assert [s["step_type"] for s in job["steps"]] == ["convert:0", "convert:1", "convert:2", "subtitle:pt-BR", "scenes:pt-BR"]
    ana.delete(f"/api/conversion-profiles/{mine['id']}")
    assert db.get_job_detail(job["id"])["options"]["conversions"][2]["spec"]["codec"] == "h265"
    for body, err in (([mine["id"]], "profile_not_found"), ("1", "profiles_invalid"), ([True], "profiles_invalid"),
                      (list(range(1, 13)), "too_many_profiles")):
        r = ana.post("/api/jobs", json={"video_id": vid["id"], "profile_ids": body})
        assert (r.status_code, r.get_json()["error"]) == (400, err)
    other = ana.post("/api/conversion-profiles", json={"name": "Meu", "spec": {}}).get_json()["profile"]["id"]
    assert bia.post("/api/jobs", json={"video_id": vid["id"], "profile_ids": [other]}).status_code == 400
    assert bia.post("/api/downloads", json={"urls": ["https://youtu.be/x"], "profile_ids": [other]}).get_json()["error"] == "profile_not_found"
    d = ana.post("/api/downloads", json={"urls": ["https://youtu.be/x"], "profile_ids": [other]}).get_json()["downloads"][0]
    assert [c["name"] for c in d["options"]["conversions"]] == ["Meu"]
    # without profile_ids, the old API still guarantees the web version
    old = ana.post("/api/jobs", json={"video_id": vid["id"], "resolutions": []}).get_json()["job"]
    assert old["steps"][0]["step_type"] == "transcode:720p"


@needs_ffmpeg
def test_profiles_generate_only_what_was_chosen(env):
    client, db, idx, root = env
    ana = client("ana")
    src = root / "RAW/Curso/aula.mp4"
    _make(src)
    vid = _video(db, src)
    ana.post("/api/conversion-profiles", json={"name": "Celular é leve", "spec": {"codec": "h265", "height": 0, "fps": 30, "speed": "fast"}})
    before = src.read_bytes()
    job = _run(ana, db, idx, vid, ["Celular é leve", "Web 720p", "Web 4K"])
    assert job["status"] == "completed", job["error_message"]
    # 720p and 4K of a 360p original would give the same file: only one is generated
    assert [(s["status"], s["checkpoint"].get("reason")) for s in job["steps"]] == [("completed", None), ("skipped", "duplicate"), ("completed", None)]
    web = root / "720p/Curso/aula_720p.mp4"
    [mobile] = (root / "CONVERTED/Curso").glob("*.mp4")
    assert mobile.name.startswith("aula_celular-e-leve_v") and src.read_bytes() == before
    assert (_probe(web)["codec_name"], _probe(web)["height"]) == ("h264", 360)
    m = _probe(mobile)
    assert (m["codec_name"], m["codec_tag_string"], m["height"], m["avg_frame_rate"]) == ("hevc", "hvc1", 360, "30/1")
    assert db.get_video_by_id(vid["id"])["play_path"] == str(web)
    labels = [v["label"] for v in ana.get(f"/api/resolutions?video_path={web}").get_json()["variants"]]
    assert labels == ["720p", "RAW", "Celular é leve · H.265 360p"]
    assert idx.enqueue_existing_videos() == 0        # generated files do not become new videos


@needs_ffmpeg
def test_h265_only_keeps_original_in_player(env):
    client, db, idx, root = env
    ana = client("ana")
    src = root / "RAW/Curso/b.mp4"
    _make(src)
    vid = _video(db, src)
    assert _run(ana, db, idx, vid, ["H.265 1080p"])["status"] == "completed"
    assert db.get_video_by_id(vid["id"])["play_path"] == str(src)
    assert not (root / "720p").exists() and len(list(root.rglob("*.mp4"))) == 2
    assert _run(ana, db, idx, vid, [])["steps"] == []


@needs_ffmpeg
def test_play_path_is_frozen_after_indexing(env):
    client, db, idx, root = env
    ana = client("ana")
    src = root / "RAW/Curso/c.mp4"
    _make(src)
    vid = _video(db, src)
    job = db.create_job(video_id=vid["id"], created_by=None, options={"generate_scenes": False})
    db.update_step(job["steps"][0]["id"], status="running")
    db.control_job(job["id"], "cancel")
    assert _run(ana, db, idx, vid, ["Web 720p"])["status"] == "completed"
    assert (root / "720p/Curso/c_720p.mp4").exists() and db.get_video_by_id(vid["id"])["play_path"] == str(src)


@needs_ffmpeg
def test_one_failed_conversion_does_not_stop_the_rest(env, monkeypatch):
    client, db, idx, root = env
    ana = client("ana")
    src = root / "RAW/Curso/d.mp4"
    _make(src)
    vid = _video(db, src)
    real, broken, indexed = idx._run_ffmpeg, [True], []

    def flaky(job, step, cmd, label, worker):
        if broken[0] and label == "Web 720p":
            raise RuntimeError("disco cheio")
        real(job, step, cmd, label, worker)

    monkeypatch.setattr(idx, "_run_ffmpeg", flaky)
    monkeypatch.setattr(idx, "run_subtitle_step", lambda job, step, *a: (indexed.append(1), db.update_step(step["id"], status="completed", progress_pct=100)))
    job = _run(ana, db, idx, vid, ["Web 720p", "H.265 1080p"], generate_subtitles=True)
    assert job["status"] == "failed" and "disco cheio" in job["error_message"]
    assert [s["status"] for s in job["steps"]] == ["failed", "completed", "completed"] and not list(root.rglob("*.tmp.mp4"))
    broken[0] = False
    db.control_job(job["id"], "retry")
    idx.execute_job(db.claim_next_job("w1"), None, None, "w1")
    job = db.get_job_detail(job["id"])
    assert job["status"] == "completed" and len(indexed) == 1       # only the conversion was redone


@needs_ffmpeg
def test_real_ffmpeg_error_is_reported(env):
    client, db, idx, root = env
    src = root / "RAW/Curso/e.mp4"
    src.write_bytes(b"nada")
    job = _run(client("ana"), db, idx, _video(db, src), ["Web 720p"])
    assert job["status"] == "failed" and "Invalid data" in job["error_message"]


@pytest.mark.parametrize("path,codec,ok", [
    ("/v/a.mp4", "H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10", True), ("/v/a.mkv", "h264", False),
    ("/v/a.mp4", "H.265 / HEVC (High Efficiency Video Coding)", False), ("/v/a.mp4", None, False),
])
def test_web_safe(path, codec, ok):
    from shared.conversion import web_safe
    assert web_safe(path, codec) is ok


def test_gpu_setting_needs_a_working_encoder(env):
    client, db, idx, _ = env
    db.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    root, ana = client("root"), client("ana")
    st = root.get("/api/settings").get_json()
    assert st["settings"]["conversion_device"] == "auto" and st["conversion_gpu"]["tested"] is False
    pick = lambda c, v: c.patch("/api/settings", json={"conversion_device": v}).status_code
    assert (pick(root, "nvidia"), pick(root, "amd"), pick(ana, "cpu")) == (409, 400, 403)
    db.set_setting("conversion_gpu", json.dumps({"available": True, "codecs": ["h264"], "reason": ""}))
    assert pick(root, "nvidia") == 200
    db.set_setting("conversion_gpu", json.dumps({"available": False, "codecs": [], "reason": "sem GPU"}))
    assert pick(root, "nvidia") == 200 and root.get("/api/settings").get_json()["conversion_gpu"]["reason"] == "sem GPU"


@needs_ffmpeg
def test_gpu_is_used_only_when_tested_and_falls_back_to_cpu(env, monkeypatch):
    client, db, idx, root = env
    ana, used, real = client("ana"), [], idx._run_ffmpeg

    def run(job, step, cmd, label, worker):
        gpu = any("nvenc" in c for c in cmd)
        used.append("gpu" if gpu else "cpu")
        if gpu:
            raise RuntimeError("Cannot load libnvidia-encode.so.1")
        real(job, step, cmd, label, worker)

    monkeypatch.setattr(idx, "_run_ffmpeg", run)
    db.set_setting("conversion_device", "nvidia")
    for name, codecs, expected in (("g1", [], ["cpu"]), ("g2", ["h265"], ["cpu"]), ("g3", ["h264"], ["gpu", "cpu"])):
        src = root / f"RAW/Curso/{name}.mp4"
        _make(src, secs=1)
        idx.NVIDIA.update(available=bool(codecs), codecs=codecs)
        used.clear()
        job = _run(ana, db, idx, _video(db, src), ["Web 720p"])
        assert job["status"] == "completed" and used == expected
    done = job["steps"][0]["checkpoint"]
    assert (done["device"], done["gpu_error"]) == ("cpu", "Cannot load libnvidia-encode.so.1")
    assert done["seconds"] >= 0 and done["size_bytes"] > 0


def test_resolve_device():
    from shared.conversion import resolve_device as r
    both = ["h264", "h265"]
    assert [r("auto", "auto", False, c, both)[0] for c in both] == ["cpu", "nvidia"]
    assert [r("auto", "nvidia", False, c, both)[0] for c in both] == ["nvidia", "nvidia"]
    assert [r("auto", "cpu", False, c, both)[0] for c in both] == ["cpu", "cpu"]
    assert r("gpu", "cpu", False, "h264", both) == ("nvidia", None) and r("cpu", "nvidia", False, "h265", both) == ("cpu", None)
    assert r("gpu", "auto", True, "h265", both) == ("cpu", "forced_cpu")
    assert r("gpu", "auto", False, "h265", ["h264"]) == ("cpu", "gpu_unavailable")
    assert r("auto", "auto", False, "h265", []) == ("cpu", None)


@needs_ffmpeg
def test_profile_device_and_force_cpu(env, monkeypatch):
    client, db, idx, root = env
    ana, used, real = client("ana"), [], idx._run_ffmpeg

    def run(job, step, cmd, label, worker):
        gpu = any("nvenc" in c for c in cmd)
        used.append("gpu" if gpu else "cpu")
        if gpu:     # no GPU in the tests: swaps the encoder and runs for real
            i = cmd.index("-c:v")
            cmd = cmd[:i] + ["-c:v", "libx264"] + cmd[cmd.index("-pix_fmt"):]
        real(job, step, cmd, label, worker)

    monkeypatch.setattr(idx, "_run_ffmpeg", run)
    idx.NVIDIA.update(available=True, codecs=["h264", "h265"])
    for name, device in (("Na CPU", "cpu"), ("Na GPU", "gpu")):
        assert ana.post("/api/conversion-profiles", json={"name": name, "spec": {"height": 0, "device": device}}).status_code == 201
    assert ana.post("/api/conversion-profiles", json={"name": "x", "spec": {"device": "tpu"}}).get_json()["error"] == "device_invalid"
    server = ana.get("/api/conversion-profiles").get_json()["server"]
    assert server["auto"] == {"h264": "cpu", "h265": "cpu"}      # the GPU test has not been recorded yet
    for name, force, expected in (("a", "0", ["cpu", "gpu"]), ("b", "1", ["cpu"])):
        db.set_setting("conversion_force_cpu", force)
        src = root / f"RAW/Curso/{name}.mp4"
        _make(src, secs=1)
        used.clear()
        job = _run(ana, db, idx, _video(db, src), ["Na CPU", "Na GPU"])
        # same setting on different processors = two files; with CPU forced, only one
        assert job["status"] == "completed" and used == expected, job["error_message"]
    assert sorted(f["device"] for f in db.list_video_files()) == ["cpu", "cpu", "nvidia"]


def test_nvenc_command():
    from shared import conversion as c
    cmd = c.build_command("in", "out", c.effective({**c.DEFAULT_SPEC, "codec": "h265", "speed": "slow"}, 1080, 30), "nvidia")
    assert "hevc_nvenc" in cmd and "-crf" not in cmd and cmd[cmd.index("-preset") + 1] == "p7" and "hvc1" in cmd
    assert cmd[cmd.index("-cq") + 1] == str(26 + c.NVENC_CQ_OFFSET["h265"])
