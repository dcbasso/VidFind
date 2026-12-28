"""Converter: rules, permissions, queue and conversion with real ffmpeg."""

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
if not shutil.which("ffmpeg"):
    pytest.skip("ffmpeg ausente", allow_module_level=True)


def _streams(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    return [s for s in d["streams"] if s["codec_type"] == "video"], [s for s in d["streams"] if s["codec_type"] == "audio"], d["format"]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path / "videos"))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_OUTPUT_PATH", str(tmp_path / "srt"))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    raw = tmp_path / "videos" / "RAW"
    raw.mkdir(parents=True)
    import shared.db as db_mod
    import shared.media as media_mod
    import convert_routes
    import app as web_app_mod
    import indexer as idx
    for m in (db_mod, media_mod, convert_routes, web_app_mod, idx):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    for e, role in (("ana", "editor"), ("bia", "editor"), ("adm", "admin")):
        db_mod.create_user(email=f"{e}@x.com", name=e, password="secretpassword", role=role)

    def client(name):
        c = web_app_mod.app.test_client()
        assert c.post("/api/auth/login", json={"email": f"{name}@x.com", "password": "secretpassword"}).status_code == 200
        return c

    movie, voice = raw / "filme.mp4", raw / "locucao.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=2", "-f", "lavfi", "-i",
                    "sine=frequency=440:d=2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-metadata:s:a:0", "language=por", str(movie)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:d=5", str(voice)], check=True)
    video = db_mod.upsert_video(raw_path=str(movie), play_path=str(movie), folder="RAW", name="filme", duration=2.0)
    audio = db_mod.upsert_video(raw_path=str(voice), play_path=str(voice), folder="RAW", name="locucao", duration=5.0)
    return client, db_mod, idx, video, audio


def _spec(**kw):
    from shared.convert import BASE
    return {**BASE, **kw}


def _convert(c, video, items):
    return c.post("/api/convert", json={"video_path": video["play_path"], "items": items})


def _run(db, idx, job_id):
    job = db.get_job_detail(job_id)
    idx.execute_job(job, None, None, "w1")
    return db.get_job_detail(job_id)


def test_rules_refuse_what_makes_no_sense(env):
    client, _, _, video, _ = env
    c = client("ana")
    check = lambda **kw: c.post("/api/convert/check", json={"video_path": video["play_path"], **kw})
    same = _spec(vcodec="orig")
    assert check(spec=same).get_json()["error"] == "nothing_changes"
    assert check(spec={**same, "cont": "mkv"}).status_code == 200                    # the container alone already counts
    assert check(spec={**same, "cont": "webm"}).get_json()["error"] == "copy_video_not_in_container"
    assert check(spec=_spec(cont="webm")).get_json()["error"] == "vcodec_not_in_container"
    assert check(spec=_spec(cont="webm", vcodec="vp9")).get_json()["error"] == "copy_audio_not_in_container"
    assert check(spec=_spec(res="custom", w=10)).get_json()["error"] == "size_invalid"
    assert check(spec=_spec(vcodec="h264; rm -rf")).get_json()["error"] == "vcodec_invalid"
    assert check(spec=_spec(), tracks=[]).get_json()["error"] == "no_tracks"
    assert check(spec=_spec(), tracks=[{"src": f"a{video['id']}"}]).get_json()["error"] == "track_source_invalid"
    assert check(spec=_spec(), tracks=[{"src": "o1", "delay": 99999}]).get_json()["error"] == "tracks_invalid"
    up = check(spec=_spec(res="720")).get_json()
    assert up["upscale"] and up["playable"] and up["estimate_bytes"] > 0


def test_source_lists_presets_and_audios(env):
    client, _, _, video, audio = env
    from shared import tech
    tech.scan()
    d = client("ana").get("/api/convert/source", query_string={"video_path": video["play_path"]}).get_json()
    assert d["source"]["height"] == 360 and d["source"]["tracks"][0]["codec"] == "aac"
    assert [p["key"] for p in d["presets"]] == ["web", "mobile", "fhd", "archive", "edit",
                                                "a_mp3", "a_podcast", "a_aac", "a_flac", "a_tv"]
    assert d["outputs"] == ["video", "audio"]
    assert d["audios"] == [{"id": audio["id"], "name": "locucao", "copy": ["mkv", "mov"]}]
    assert d["original_tracks"] == [{"src": "o1", "lang": "pt", "delay": 0}]
    d = client("ana").get("/api/convert/source", query_string={"video_path": audio["play_path"]}).get_json()
    assert d["kind"] == "audio" and d["outputs"] == ["audio"] and d["presets"][0]["key"] == "a_mp3"
    assert client("ana").get("/api/convert/source", query_string={"video_path": "/nada"}).status_code == 404


def test_converts_in_order_with_several_tracks(env):
    client, db, idx, video, audio = env
    c = client("ana")
    ext = f"a{audio['id']}"
    r = _convert(c, video, [
        {"name": "Duas faixas", "spec": _spec(cont="mkv", vcodec="orig"),
         "tracks": [{"src": ext, "lang": "en", "delay": 500}, {"src": "o1", "lang": "pt", "delay": 0}]},
        {"spec": _spec(cont="webm", vcodec="vp9", acodec="opus", res="custom", w=320, h=320, rate="economy"),
         "tracks": [{"src": "o1", "lang": "pt", "delay": -200}, {"src": ext, "lang": "es", "delay": 300}]},
        {"spec": _spec(cont="mov", vcodec="prores", acodec="pcm")},
        {"spec": _spec(vcodec="h265", rate="4", acodec="none")},
    ])
    assert r.status_code == 201, r.get_json()
    job = _run(db, idx, r.get_json()["job_id"])
    assert [s["step_type"].split(":")[0] for s in job["steps"]] == ["conv"] * 4
    assert job["status"] == "completed", [s["error_message"] for s in job["steps"]]
    rows = {row["id"]: row for row in c.get("/api/convert", query_string={"video_path": video["play_path"]}).get_json()["conversions"]}
    out = [rows[i] for i in r.get_json()["ids"]]
    assert [o["state"] for o in out] == ["ready"] * 4
    assert [o["playable"] for o in out] == [False, True, False, False]

    def probe(row):
        data = c.get(f"/api/convert/{row['id']}/file?download=1")
        assert data.status_code == 200 and "attachment" in data.headers["Content-Disposition"]
        return _streams(db.get_conversion(row["id"])["output_path"])

    v, a, fmt = probe(out[0])
    assert v[0]["codec_name"] == "h264" and [s["tags"]["language"] for s in a] == ["eng", "por"]
    assert a[0]["disposition"]["default"] == 1 and a[1]["disposition"]["default"] == 0
    assert float(fmt["duration"]) < 2.3                      # the 5 s audio is cut to the length of the video
    v, a, _ = probe(out[1])
    assert (v[0]["codec_name"], v[0]["width"], v[0]["height"]) == ("vp9", 320, 180)
    assert [s["codec_name"] for s in a] == ["opus", "opus"]
    v, a, _ = probe(out[2])
    assert v[0]["codec_name"] == "prores" and a[0]["codec_name"] == "pcm_s24le"
    v, a, _ = probe(out[3])
    assert v[0]["codec_name"] == "hevc" and not a

    # does not become item state nor enter the player versions
    assert db.get_latest_job_for_video_path(video["play_path"]) is None
    assert db.list_video_files(video["id"]) == []


def test_delete_permission_and_video_removal(env):
    client, db, idx, video, _ = env
    r = _convert(client("ana"), video, [{"preset": "web"}, {"preset": "mobile"}])
    first, second = r.get_json()["ids"]
    assert client("bia").delete(f"/api/convert/{first}").status_code == 404
    assert client("ana").delete(f"/api/convert/{first}").status_code == 200
    job = _run(db, idx, r.get_json()["job_id"])
    assert [s["status"] for s in job["steps"]] == ["skipped", "completed"]
    out = Path(db.get_conversion(second)["output_path"])
    assert out.is_file() and out.parent.parent.name == ".converted"
    assert client("bia").get("/api/convert").get_json()["conversions"] == []
    from shared import video_delete
    video_delete.delete(db.get_video_by_id(video["id"]), str(out.parents[2]), str(out.parents[3] / "srt"), lambda p: None)
    assert not out.exists() and not out.parent.exists() and db.get_conversion(second) is None


def test_profiles_are_private(env):
    client, _, _, _, _ = env
    ana, bia = client("ana"), client("bia")
    r = ana.post("/api/convert/profiles", json={"name": "Meu", "spec": _spec(cont="mkv")})
    pid = r.get_json()["profile"]["id"]
    assert r.status_code == 201 and bia.get("/api/convert/profiles").get_json()["profiles"] == []
    assert bia.patch(f"/api/convert/profiles/{pid}", json={"name": "x", "spec": _spec()}).status_code == 404
    assert bia.delete(f"/api/convert/profiles/{pid}").status_code == 404
    assert ana.patch(f"/api/convert/profiles/{pid}", json={"name": "Outro", "spec": _spec()}).get_json()["profile"]["name"] == "Outro"
    assert ana.post("/api/convert/profiles", json={"name": "", "spec": _spec()}).get_json()["error"] == "name_invalid"


def test_empty_output_is_a_failure(env, monkeypatch):
    client, db, idx, video, _ = env
    c = client("ana")
    r = _convert(c, video, [{"preset": "web"}])
    # ffmpeg "succeeds" but writes nothing usable, as with an original that does not decode
    monkeypatch.setattr(idx, "_run_ffmpeg", lambda job, step, cmd, *a: Path(cmd[-1]).write_bytes(b"x" * 261))
    job = _run(db, idx, r.get_json()["job_id"])
    assert job["steps"][0]["status"] == "failed"
    row = c.get("/api/convert").get_json()["conversions"][0]
    assert row["state"] == "failed" and "came out empty" in row["error"]
    assert c.get(f"/api/convert/{row['id']}/file").status_code == 404


def _audio(**kw):
    from shared.convert import AUDIO_BASE
    return {**AUDIO_BASE, **kw}


def _image(**kw):
    from shared.convert import IMAGE_BASE
    return {**IMAGE_BASE, **kw}


def test_audio_outputs_from_audio_and_from_video(env):
    client, db, idx, video, audio = env
    c = client("ana")
    r = _convert(c, audio, [
        {"spec": _audio(start=1, end=3, fade_in=0.5, ch="1", sr="44.1", abr="128")},
        {"preset": "a_podcast"},
        {"spec": _audio(fmt="opus")},
        {"preset": "a_tv"},
    ])
    assert r.status_code == 201, r.get_json()
    job = _run(db, idx, r.get_json()["job_id"])
    assert job["status"] == "completed", [s["error_message"] for s in job["steps"]]
    first = db.get_conversion(r.get_json()["ids"][0])
    _, a, fmt = _streams(first["output_path"])
    assert (a[0]["codec_name"], a[0]["channels"], a[0]["sample_rate"]) == ("mp3", 1, "44100")
    assert 1.9 < float(fmt["duration"]) < 2.2
    tv = db.get_conversion(r.get_json()["ids"][3])
    assert tv["output_path"].endswith(".wav") and _streams(tv["output_path"])[1][0]["codec_name"] == "pcm_s24le"

    r = _convert(c, video, [{"spec": _audio(fmt="flac")}])
    assert _run(db, idx, r.get_json()["job_id"])["status"] == "completed"
    row = c.get("/api/convert", query_string={"video_path": video["play_path"]}).get_json()["conversions"][0]
    v, a, _ = _streams(db.get_conversion(row["id"])["output_path"])
    assert row["state"] == "ready" and row["playable"] and not v and a[0]["codec_name"] == "flac"


def test_audio_rules(env):
    client, _, _, video, audio = env
    c = client("ana")
    check = lambda item, spec: c.post("/api/convert/check", json={"video_path": item["play_path"], "spec": spec}).get_json()
    assert check(audio, _audio(fmt="wav"))["error"] == "nothing_changes"
    assert check(audio, _audio(fmt="wav", start=1))["estimate_bytes"] > 0
    assert check(audio, _audio(start=9))["error"] == "start_invalid"
    assert check(audio, _audio(fade_in="x"))["error"] == "fade_in_invalid"
    assert check(audio, _audio(track=2))["error"] == "track_invalid"
    assert check(audio, _audio(sr="96"))["error"] == "sr_invalid"
    assert check(audio, _spec())["error"] == "kind_not_for_source"
    assert check(video, _image())["error"] == "kind_not_for_source"
    r = c.post("/api/convert/profiles", json={"name": "Corte", "spec": _audio(start=1, end=2, track=3)})
    assert r.get_json()["profile"]["spec"]["start"] is None and r.get_json()["profile"]["spec"]["track"] == 1


def _photo(db, tmp_videos: Path, name="foto.jpg", mode="RGB"):
    from PIL import Image
    path = tmp_videos / "RAW" / name
    img = Image.new(mode, (800, 400), (200, 30, 30, 0) if mode == "RGBA" else (200, 30, 30))
    kwargs = {}
    if mode == "RGB":
        exif = Image.Exif()
        exif[0x010F] = "Marca"
        exif[0x0112] = 6                                             # photographed upright
        exif[0x8825] = {1: "S", 2: (23.0, 33.0, 0.0), 3: "W", 4: (46.0, 38.0, 0.0)}
        kwargs = {"exif": exif.tobytes(),
                  "xmp": b'<x:xmpmeta xmlns:x="adobe:ns:meta/">GPSLatitude="23,33S"</x:xmpmeta>'}
    img.save(path, **kwargs)
    return db.upsert_video(raw_path=str(path), play_path=str(path), folder="RAW", name=path.stem)


def test_images_are_converted_at_once(env, tmp_path):
    client, db, _, _, _ = env
    from shared import images
    photo = _photo(db, tmp_path / "videos")
    c = client("ana")
    d = c.get("/api/convert/source", query_string={"video_path": photo["play_path"]}).get_json()
    assert d["kind"] == "image" and d["source"]["gps"] and (d["source"]["width"], d["source"]["height"]) == (400, 800)
    formats = d["formats"]
    items = [{"spec": _image(fmt=f, meta=m, res="640")} for f in formats for m in ("keep", "nogps", "none")]
    made = []
    for start in range(0, len(items), 10):
        r = _convert(c, photo, items[start:start + 10])
        assert r.status_code == 201 and r.get_json()["job_id"] is None, r.get_json()
        made += r.get_json()["ids"]
    from PIL import Image
    for cid, item in zip(made, items):
        spec, row = item["spec"], db.get_conversion(cid)
        label = (spec["fmt"], spec["meta"])
        with Image.open(row["output_path"]) as out:
            exif = out.getexif()
            assert out.size == (320, 640), label                     # rotation applied, without upscaling
            assert exif.get(0x0112) in (None, 1), label
            make, gps = exif.get(0x010F), dict(exif.get_ifd(0x8825))
        assert b"GPSLatitude" not in Path(row["output_path"]).read_bytes(), label
        assert make == (None if spec["meta"] == "none" else "Marca"), label
        assert bool(gps) == (spec["meta"] == "keep" and spec["fmt"] != "tiff"), label     # TIFF: only the basics
    rows = c.get("/api/convert").get_json()["conversions"]
    assert {r["state"] for r in rows} == {"ready"}
    assert c.get(f"/api/convert/{made[0]}/file").mimetype == "image/jpeg"
    assert c.delete(f"/api/convert/{made[0]}").status_code == 200
    assert c.get("/api/convert", query_string={"video_path": photo["play_path"]}).get_json()["conversions"]


def test_image_rules_and_transparency(env, tmp_path):
    client, db, _, _, _ = env
    from PIL import Image
    logo = _photo(db, tmp_path / "videos", "logo.png", "RGBA")
    c = client("ana")
    check = lambda spec: c.post("/api/convert/check", json={"video_path": logo["play_path"], "spec": spec}).get_json()
    assert check(_image(fmt="png"))["error"] == "nothing_changes"
    assert check(_image(fmt="png", res="3840"))["error"] == "nothing_changes"           # never upscales
    assert check(_image(res="custom", w=2))["error"] == "size_invalid"
    assert check(_image(fmt="bmp"))["error"] == "fmt_invalid"
    assert not check(_image(fmt="tiff"))["playable"]
    r = _convert(c, logo, [{"spec": _image(bg="black")}, {"spec": _image(fmt="webp")}])
    jpg, webp = (db.get_conversion(i)["output_path"] for i in r.get_json()["ids"])
    assert Image.open(jpg).getpixel((5, 5)) == (0, 0, 0)
    assert Image.open(webp).mode == "RGBA"


def test_broken_image_leaves_nothing_behind(env, tmp_path):
    client, db, _, _, _ = env
    photo = _photo(db, tmp_path / "videos")
    path = Path(photo["raw_path"])
    path.write_bytes(path.read_bytes()[:len(path.read_bytes()) // 2])
    c = client("ana")
    r = _convert(c, photo, [{"preset": "i_web"}])
    assert r.status_code in (400, 422), r.get_json()
    assert c.get("/api/convert").get_json()["conversions"] == []
    assert not list((tmp_path / "videos").glob(".converted/*/*"))


def _subs(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_streams", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return [(s["codec_name"], (s.get("tags") or {}).get("language")) for s in json.loads(out)["streams"]]


def _transcribe(tmp_path, *langs):
    for folder in (tmp_path / "RAW", tmp_path / "srt" / "RAW"):     # web and worker; in production it is the same /srt
        folder.mkdir(parents=True, exist_ok=True)
        for lang in langs:
            (folder / f"filme{lang}.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nOLA MUNDO\n", encoding="utf-8")


def _changed_pixels(a, b):
    """Very different pixels at the bottom of the frame at 1 s (where the subtitle is burned in)."""
    frame = lambda path: subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(path), "-frames:v", "1", "-vf",
                                         "crop=iw:ih/4:0:ih*3/4", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                                        capture_output=True, check=True).stdout
    return sum(1 for x, y in zip(frame(a), frame(b)) if abs(x - y) > 60)


def test_subtitle_rules(env, tmp_path):
    client, _, _, video, _ = env
    c = client("ana")
    check = lambda **kw: c.post("/api/convert/check", json={"video_path": video["play_path"], "spec": _spec(**kw)}).get_json()
    assert check(subs="embed")["error"] == "no_subtitles"
    assert check(subs="burn")["error"] == "no_subtitles"
    _transcribe(tmp_path, "", ".en")
    src = c.get("/api/convert/source", query_string={"video_path": video["play_path"]}).get_json()["source"]
    assert src["transcripts"] == [{"key": "main", "lang": "pt-BR"}, {"key": "en", "lang": "en"}]
    assert str(tmp_path) not in json.dumps(src)                         # server paths do not leak
    assert check(subs="embed", vcodec="orig")["spec"]["sub_src"] == "all"     # embedding alone is not "nothing changes"
    assert check(subs="burn")["spec"]["sub_src"] == "auto"
    assert check(subs="burn", vcodec="orig")["error"] == "burn_needs_encoding"
    assert check(subs="embed", sub_src="t:es")["error"] == "no_subtitles"
    assert check(subs="embed", sub_src="../x")["error"] == "sub_src_invalid"
    assert check(subs="burn", sub_size="huge")["error"] == "sub_size_invalid"
    from shared.convert import profile_spec
    assert profile_spec(_spec(subs="burn", sub_src="o2"))["sub_src"] == "auto"
    assert profile_spec(_spec(subs="embed", sub_src="o2"))["sub_src"] == "all"


def test_subtitles_embedded_burned_and_from_the_original(env, tmp_path):
    client, db, idx, video, _ = env
    c = client("ana")
    _transcribe(tmp_path, "", ".en")
    r = _convert(c, video, [
        {"spec": _spec(subs="embed", vcodec="orig")},
        {"spec": _spec(subs="embed", cont="mkv", sub_src="t:en")},
        {"spec": _spec(subs="embed", cont="webm", vcodec="vp9", acodec="opus")},
        {"spec": _spec(subs="burn", sub_size="large")},
        {"spec": _spec(subs="none", cont="mov")},
    ])
    assert r.status_code == 201, r.get_json()
    job = _run(db, idx, r.get_json()["job_id"])
    assert job["status"] == "completed", [s["error_message"] for s in job["steps"]]
    out = [db.get_conversion(i)["output_path"] for i in r.get_json()["ids"]]
    assert _subs(out[0]) == [("mov_text", "por"), ("mov_text", "eng")]
    assert _subs(out[1]) == [("subrip", "eng")]
    assert _subs(out[2]) == [("webvtt", "por"), ("webvtt", "eng")]
    assert _subs(out[3]) == [] and _subs(out[4]) == []
    assert _changed_pixels(out[3], out[4]) > 300                       # the text really is in the picture

    # subtitles already in the original: keep, burn in, and removing becomes a change
    mkv = tmp_path / "videos" / "RAW" / "legendado.mkv"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video["play_path"], "-i", str(tmp_path / "RAW" / "filme.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "srt", "-metadata:s:s:0", "language=spa", str(mkv)],
                   check=True)
    item = db.upsert_video(raw_path=str(mkv), play_path=str(mkv), folder="RAW", name="legendado", duration=2.0)
    keep = _spec(cont="mkv", vcodec="orig", subs="embed", sub_src="orig")
    check = lambda spec: c.post("/api/convert/check", json={"video_path": item["play_path"], "spec": spec}).get_json()
    assert check(keep)["error"] == "nothing_changes"
    assert "error" not in check({**keep, "subs": "none"})
    r = _convert(c, item, [{"spec": {**keep, "cont": "mp4"}}, {"spec": _spec(subs="burn", sub_pos="bottom", sub_bg="box")}])
    assert r.status_code == 201, r.get_json()
    job = _run(db, idx, r.get_json()["job_id"])
    assert job["status"] == "completed", [s["error_message"] for s in job["steps"]]
    first, second = (db.get_conversion(i)["output_path"] for i in r.get_json()["ids"])
    assert _subs(first) == [("mov_text", "spa")] and _changed_pixels(second, out[4]) > 300


def test_batch_plan_skips_what_does_not_fit_and_groups_results(env, tmp_path):
    client, db, idx, video, audio = env
    c = client("ana")
    other = tmp_path / "videos" / "RAW" / "outro.mp4"
    shutil.copy(video["play_path"], other)
    second = db.upsert_video(raw_path=str(other), play_path=str(other), folder="RAW", name="outro", duration=2.0)
    _transcribe(tmp_path, "")                                           # only "filme" has subtitles
    paths = [video["play_path"], second["play_path"]]
    plan = c.post("/api/convert/plan", json={"video_paths": paths, "items": [{"preset": "web"}, {"spec": _spec(subs="burn")}]}).get_json()
    assert [i["fits"] for i in plan["items"]] == [2, 1] and plan["items"][1]["errors"] == {"no_subtitles": 1}
    assert [v["errors"] for v in plan["videos"]] == [[None, None], [None, "no_subtitles"]]
    assert plan["items"][0]["estimate_bytes"] > 0
    assert c.post("/api/convert/plan", json={"video_paths": paths * 40 and []}).get_json()["error"] == "batch_size"
    assert c.post("/api/convert/plan", json={"video_paths": paths, "items": [{"spec": {"cont": "x"}}]}).status_code == 400

    send = lambda path, **kw: c.post("/api/convert", json={"video_path": path, "items": [{"preset": "web"}], **kw})
    assert send(paths[0], batch="../..").get_json()["error"] == "batch_invalid"
    for path in paths:
        assert send(path, batch="lote0001abc").status_code == 201
    assert send(paths[0]).status_code == 201                             # outside the batch
    rows = c.get("/api/convert", query_string={"batch": "lote0001abc"}).get_json()["conversions"]
    assert sorted(r["video_name"] for r in rows) == ["filme", "outro"] and {r["batch"] for r in rows} == {"lote0001abc"}
    assert client("bia").get("/api/convert", query_string={"batch": "lote0001abc"}).get_json()["conversions"] == []


def test_timing_classifies_constant_and_variable():
    from shared import tech
    assert tech.classify_timing([i / 25 for i in range(100)])["mode"] == "cfr"
    jitter = tech.classify_timing([round(i / 29.97, 3) for i in range(300)])      # MKV in milliseconds
    assert jitter["mode"] == "cfr" and 29.9 < jitter["fps_max"] < 30.1
    gap = tech.classify_timing([i / 25 for i in range(100) if i != 40])
    assert gap == {"mode": "vfr", "fps_min": 12.5, "fps_max": 25.0, "irregular": 1}
    assert tech.classify_timing([0.0]) == {}


def test_frame_rate_is_kept_or_fixed_and_shown(env, tmp_path):
    client, db, idx, video, audio = env
    from shared import tech
    path = Path(video["raw_path"])
    odd = path.with_name("variavel.mp4")            # without a frame in the middle: truly variable rate
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vf", "select='not(eq(n,20))'", "-fps_mode",
                    "passthrough", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy", str(odd)], check=True)
    other = db.upsert_video(raw_path=str(odd), play_path=str(odd), folder="RAW", name="variavel", duration=2.0)
    tech.scan()
    c = client("ana")
    source = lambda v: c.get("/api/convert/source", query_string={"video_path": v["play_path"]}).get_json()["source"]
    assert source(video)["fps_mode"] == "cfr" and source(other)["fps_mode"] == "vfr"
    library = c.get("/api/library", query_string={"fpsmode": "vfr"}).get_json()
    assert [i["video_name"] for i in library["items"]] == ["variavel"]

    def made(item, spec):
        r = _convert(c, item, [{"spec": spec}])
        assert r.status_code == 201, r.get_json()
        _run(db, idx, r.get_json()["job_id"])
        row = c.get("/api/convert", query_string={"video_path": item["play_path"]}).get_json()["conversions"][0]
        assert row["state"] == "ready", row["error"]
        return row["info"]

    assert made(video, _spec())["fps_mode"] == "cfr"
    assert made(other, _spec())["fps_mode"] == "vfr"             # variable stays variable…
    fixed = made(other, _spec(fps="cfr"))                        # …unless requested
    assert fixed["fps_mode"] == "cfr" and fixed["width"] == 640


def test_old_sheets_are_measured_again(env):
    client, db, idx, video, audio = env
    from shared import tech
    tech.scan()
    conn = db.get_db()
    conn.execute("UPDATE video_tech SET fps_mode = NULL")
    conn.close()
    assert tech.scan() == 1                                      # video only; audio has no frames
    assert tech.get(video["id"])["video"]["fps_mode"] == "cfr" and tech.scan() == 0


def test_extracted_audio_is_grouped_by_content(env):
    client, db, idx, video, audio = env
    c = client("ana")
    from shared import tech
    tech.scan()
    r = _convert(c, video, [{"preset": "a_mp3"}, {"preset": "a_flac"}])
    _run(db, idx, r.get_json()["job_id"])
    r = _convert(c, audio, [{"preset": "a_mp3"}])             # from an audio item it is not "taken from video"
    _run(db, idx, r.get_json()["job_id"])
    get = lambda **q: client("bia").get("/api/convert/extracted", query_string=q).get_json()["items"]
    [group] = get()
    assert group["video_name"] == "filme" and group["track"] == 1 and group["language"] == "por"
    assert sorted(f["spec"]["fmt"] for f in group["files"]) == ["flac", "mp3"]
    assert not any(f["can_delete"] for f in group["files"])
    assert "output_path" not in json.dumps(group) and "raw_path" not in json.dumps(group)
    assert get(q="FIL") and get(q="nada") == [] and get(video_path=audio["play_path"]) == []


def test_sort_preference_is_saved_per_menu(env):
    client = env[0]
    c = client("ana")
    assert c.patch("/api/me/prefs", json={"sort_videos": "-created", "sort_audios": "size"}).status_code == 200
    prefs = c.get("/api/me/prefs").get_json()["prefs"]
    assert prefs["sort_videos"] == "-created" and prefs["sort_audios"] == "size" and prefs["sort_todos"] is None
    assert c.patch("/api/me/prefs", json={"sort_videos": "drop table"}).status_code == 400


# ── items taken from videos: audio and frame ────────────────────────────────

def test_extracted_audio_becomes_an_item_of_the_archive(env, tmp_path, monkeypatch):
    client, db, idx, video, audio = env
    import app as web_app
    from shared import derived, tech, video_delete
    tech.scan()
    c = client("ana")
    r = _convert(c, video, [{"preset": "a_mp3"}, {"spec": _audio(fmt="flac")}, {"spec": _audio(fmt="mp3", start=0.5, end=1.5)}])
    assert _run(db, idx, r.get_json()["job_id"])["status"] == "completed"
    assert derived.sync(str(tmp_path / "videos")) == 0          # the worker already created it: one per excerpt, not per format
    items = c.get("/api/library", query_string={"kind": "audio"}).get_json()["items"]
    made = {i["video_name"]: i for i in items if i.get("source")}
    assert sorted(made) == ["filme - audio 1", "filme - audio 1 0m00s-0m01s"]
    whole = made["filme - audio 1"]
    assert sorted(whole["formats"]) == ["flac", "mp3"] and whole["source"]["video_name"] == "filme"
    assert whole["job_status"] is None and whole["status"] == "ready"      # no transcription of its own

    path = whole["video_path"]
    assert path.endswith(".mp3") and Path(path).is_file()     # the first format that was ready
    page = c.get("/api/audio/item", query_string={"video_path": path}).get_json()
    assert page["source"]["video_path"] == video["play_path"] and page["extracted"]["track"] == 1
    assert sorted(f["fmt"] for f in page["files"]) == ["flac", "mp3"]
    assert c.get("/api/video/lineage", query_string={"video_path": video["play_path"]}).get_json()["derived"] == []
    group = c.get("/api/convert/extracted", query_string={"video_path": video["play_path"]}).get_json()["items"]
    assert path in [g["item_path"] for g in group]

    # the speech is the video's, counted from the start of the excerpt
    monkeypatch.setattr(web_app, "_fetch_segments", lambda p, lang=None: [
        {"start": 0.0, "end": 0.4, "text": "antes"}, {"start": 1.0, "end": 1.4, "text": "dentro"}] if p == video["play_path"] else [])
    part = made["filme - audio 1 0m00s-0m01s"]["video_path"]
    got = c.get("/api/transcript", query_string={"video_path": part}).get_json()
    assert got["from_source"] and [(s["text"], s["start"]) for s in got["segments"]] == [("dentro", 0.5)]

    # deleting the item takes the other formats with it, and it does not come back
    item = db.get_video_by_path(path)
    video_delete.delete(item, str(tmp_path / "videos"), str(tmp_path / "srt"), lambda paths: None)
    assert not Path(path).exists() and derived.sync(str(tmp_path / "videos")) == 0
    assert [g["start"] for g in c.get("/api/convert/extracted").get_json()["items"]] == [0.5]

    # deleting the source video does not take the item
    video_delete.delete(db.get_video_by_id(video["id"]), str(tmp_path / "videos"), str(tmp_path / "srt"), lambda paths: None)
    assert Path(part).is_file() and c.get("/api/audio/item", query_string={"video_path": part}).get_json()["source"] is None


def test_frame_is_captured_as_an_image_of_the_archive(env, tmp_path):
    client, db, _, video, audio = env
    c = client("ana")
    grab = lambda path=video["play_path"], **kw: c.post("/api/video/frame", json={"video_path": path, **kw})
    r = grab(time=1.0)
    assert r.status_code == 201, r.get_json()
    path = r.get_json()["image"]["video_path"]
    assert path.endswith("filme - quadro 0m01s000.png") and Path(path).is_file()
    info = c.get("/api/image/info", query_string={"video_path": path}).get_json()
    assert (info["image"]["width"], info["image"]["height"]) == (640, 360)
    assert info["source"] == {"name": "filme", "video_path": video["play_path"], "time": 1.0}
    [card] = c.get("/api/library", query_string={"kind": "image"}).get_json()["items"]
    assert card["source"]["time"] == 1.0
    assert grab(time=1.0, format="jpg").status_code == 201
    listed = c.get("/api/video/frames", query_string={"video_path": video["play_path"]}).get_json()["frames"]
    assert [f["time"] for f in listed] == [1.0, 1.0] and (listed[0]["width"], listed[0]["height"]) == (640, 360)

    assert grab(time=99).get_json()["error"] == "time_invalid"
    assert grab(time=-1).get_json()["error"] == "time_invalid"
    assert grab(time="nan").get_json()["error"] == "time_invalid"
    assert grab(time=0, format="gif").get_json()["error"] == "format_invalid"
    assert grab(audio["play_path"], time=0).get_json()["error"] == "kind_invalid"
    assert not list((tmp_path / "videos" / "RAW").glob(".frame-*"))

    # non-square pixel (DVD): the image comes out as the video looks
    dvd = tmp_path / "videos" / "RAW" / "dvd.mpg"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=720x576:r=25:d=1", "-vf",
                    "setsar=16/15", "-c:v", "mpeg2video", str(dvd)], check=True)
    db.upsert_video(raw_path=str(dvd), play_path=str(dvd), folder="RAW", name="dvd", duration=1.0)
    path = grab(str(dvd), time=0.2).get_json()["image"]["video_path"]
    assert c.get("/api/image/info", query_string={"video_path": path}).get_json()["image"]["width"] == 768


def test_web_copy_is_made_when_the_browser_cannot_open_the_original(env, tmp_path):
    from shared import webcopy
    client, db, idx, video, _ = env
    c = client("ana")
    dvd = tmp_path / "videos" / "RAW" / "dvd.mpg"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=720x576:r=25:d=1", "-f", "lavfi",
                    "-i", "sine=duration=1", "-c:v", "mpeg2video", "-c:a", "ac3", "-shortest", str(dvd)], check=True)
    owner = db.get_video_by_id(video["id"])["created_by"] or c.get("/api/auth/me").get_json()["user"]["id"]
    item = db.upsert_video(raw_path=str(dvd), play_path=str(dvd), folder="RAW", name="dvd", duration=1.0, created_by=owner)
    rows = lambda: c.get("/api/convert", query_string={"video_path": str(dvd)}).get_json()["conversions"]

    assert webcopy.sweep(min_age=0) == 1                    # only the DVD: the H.264 MP4 already opens in the browser
    [copy] = rows()
    assert copy["preset"] == "webcopy" and copy["playable"] and copy["spec"]["res"] == "orig"
    assert webcopy.sweep(min_age=0) == 0                    # does not queue twice
    assert c.post("/api/video/web-copy", json={"video_path": str(dvd)}).status_code == 200

    _run(db, idx, copy["job_id"])
    [copy] = rows()
    assert copy["state"] == "ready"
    out = c.get(f"/api/convert/{copy['id']}/file")
    assert out.status_code == 200 and out.mimetype == "video/mp4"
    assert db.get_video_by_id(item["id"])["play_path"] == str(dvd)      # the original is still the item

    assert c.delete(f"/api/convert/{copy['id']}").status_code == 200
    assert webcopy.sweep(min_age=0) == 0                    # what the person deleted does not come back by itself
    assert c.post("/api/video/web-copy", json={"video_path": str(dvd)}).status_code == 201   # only if the person asks
    assert c.post("/api/video/web-copy", json={"video_path": "nada"}).status_code == 404


def test_browser_support_rules():
    from shared import webcopy
    info = lambda codec, audio="aac", pix="yuv420p": {"video": {"codec": codec, "pix_fmt": pix}, "audio": [{"codec": audio}]}
    assert webcopy.playable("mp4", info("h264")) and webcopy.playable("webm", info("vp9", "opus"))
    assert not webcopy.playable("mpg", info("mpeg2video"))
    assert not webcopy.playable("mkv", info("h264"))
    assert not webcopy.playable("mp4", info("hevc"))
    assert not webcopy.playable("mp4", info("h264", "ac3"))
    assert not webcopy.playable("mp4", info("h264", pix="yuv420p10le"))
