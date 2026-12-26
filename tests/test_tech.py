"""Ficha técnica: todas as faixas de áudio, releitura quando o arquivo muda e limpeza ao apagar."""
from __future__ import annotations

import os
import subprocess

from shared import tech
from test_recipes import _client, env  # noqa: F401


def _make(path, size="1920x1080", audios=2):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={size}:d=1:r=25"]
    for n in range(audios):
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={440 * (n + 1)}:duration=1"]
    cmd += ["-map", "0:v"]
    for n in range(audios):
        cmd += ["-map", f"{n + 1}:a", f"-metadata:s:a:{n}", f"language={('por', 'eng')[n % 2]}"]
    subprocess.run(cmd + ["-pix_fmt", "yuv420p", "-shortest", str(path)], check=True)


def test_scan_records_every_audio_track_once(env, tmp_path):
    web, db, _ = env
    _make(tmp_path / "a.mp4")
    video = db.upsert_video(raw_path=str(tmp_path / "a.mp4"), folder="RAW", name="a")
    ana, q = _client(web, "ana@x.com"), {"video_path": video["play_path"]}

    assert ana.get("/api/video/tech", query_string=q).get_json() == {"status": "pending"}
    assert ana.get("/api/jobs").get_json()["tech"] == {"total": 1, "done": 0, "errors": 0}
    assert tech.scan() == 1 and tech.scan() == 0

    info = ana.get("/api/video/tech", query_string=q).get_json()
    assert info["status"] == "ok"
    assert (info["video"]["resolution"], info["video"]["orientation"], info["video"]["fps"]) == ("fhd", "horizontal", 25.0)
    assert [a["language"] for a in info["audio"]] == ["por", "eng"]
    assert str(tmp_path) not in str(info)
    conn = db.get_db()
    assert conn.execute("SELECT audio_tracks FROM video_tech").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM video_audio_tracks").fetchone()[0] == 2
    conn.close()
    assert ana.get("/api/video/tech", query_string={"video_path": "/nada.mp4"}).status_code == 404


def test_changed_file_is_read_again_and_delete_cascades(env, tmp_path):
    web, db, _ = env
    path = tmp_path / "b.mp4"
    _make(path, size="720x1280", audios=0)
    video = db.upsert_video(raw_path=str(path), folder="RAW", name="b")
    tech.scan()
    info = tech.get(video["id"])
    assert info["audio"] == [] and info["video"]["orientation"] == "vertical" and info["video"]["resolution"] == "hd"

    _make(path, audios=1)
    os.utime(path, (1, 1))
    assert tech.scan() == 1 and len(tech.get(video["id"])["audio"]) == 1

    conn = db.get_db()
    conn.execute("DELETE FROM videos WHERE id = ?", (video["id"],))
    for table in ("video_tech", "video_audio_tracks"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    conn.close()


def test_missing_and_broken_files_are_recorded_as_errors(env, tmp_path):
    web, db, _ = env
    (tmp_path / "ruim.mp4").write_bytes(b"isto nao e um video")
    broken = db.upsert_video(raw_path=str(tmp_path / "ruim.mp4"), folder="RAW", name="ruim")
    gone = db.upsert_video(raw_path=str(tmp_path / "sumiu.mp4"), folder="RAW", name="sumiu")
    assert tech.scan() == 2 and tech.scan() == 0
    assert tech.get(broken["id"])["error"] == "unreadable"
    assert tech.get(gone["id"])["error"] == "missing_file"
    assert tech.progress() == {"total": 2, "done": 2, "errors": 2}


def test_rotated_phone_video_counts_as_vertical():
    info = tech.describe({"streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                                       "side_data_list": [{"rotation": -90}]}]})
    assert (info["video"]["width"], info["video"]["height"], info["video"]["orientation"]) == (1080, 1920, "vertical")
