"""Serviço de upscaling com um modelo falso (vizinho mais próximo) e ffmpeg real: blocos e o fluxo do worker."""

from __future__ import annotations

import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "upscaler"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import upscaler  # noqa: E402
from test_edit_worker import _probe, _run, world  # noqa: E402,F401


def _nearest(tile):
    return tile.repeat(2, axis=0).repeat(2, axis=1)


def test_tiles_rebuild_the_frame_exactly():
    frame = np.random.default_rng(0).integers(0, 255, (97, 143, 3), dtype=np.uint8)
    assert np.array_equal(upscaler.upscale_frame(frame, _nearest, 2, tile=40, pad=8), _nearest(frame))


@pytest.fixture()
def service(world, monkeypatch):     # noqa: F811
    root = world[4]
    monkeypatch.setattr(upscaler, "VIDEOS_PATH", str(root))
    monkeypatch.setattr(upscaler, "load_model", lambda engine: (_nearest, 2, 256))
    server = ThreadingHTTPServer(("127.0.0.1", 0), upscaler.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("UPSCALER_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(world[1], "UPSCALE_POLL", 0.1)
    yield world
    server.shutdown()


def test_worker_upscales_with_the_service(service):
    op = {"op": "upscale", "engine": "realesrgan", "height": 1080, "sharpen": False}
    cut = {"op": "cut", "segments": [{"start": 0, "end": 2}, {"start": 9, "end": 10}]}
    e, job = _run(service, {"summary": "", "ops": [cut, {"op": "vertical", "mode": "crop"}, op]})
    assert job["status"] == "completed", job.get("error_message")
    dur, kinds = _probe(e["output_path"])
    assert (kinds["video"]["width"], kinds["video"]["height"]) == (1080, 1920) and "audio" in kinds
    assert 2.7 < dur < 3.3
    assert [p.name for p in Path(e["output_path"]).parent.iterdir()] == [Path(e["output_path"]).name]   # sem sobras


def test_service_refuses_paths_outside_edits(service):
    from shared import upscaling
    src = service[5]
    with pytest.raises(OSError):      # 400
        upscaling.call("POST", "/run", {"engine": "realesrgan", "src": str(src), "dst": str(src.parent / "x.mp4")})


def test_worker_reports_missing_service(world, monkeypatch):     # noqa: F811
    monkeypatch.delenv("UPSCALER_URL", raising=False)
    op = {"op": "upscale", "engine": "realesrgan", "height": 1080}
    e, job = _run(world, {"summary": "", "ops": [op]})
    assert job["status"] == "failed" and "upscaling" in job["error_message"]


def test_extras_need_gpu_and_the_image(monkeypatch, tmp_path):
    (tmp_path / "inference_cli.py").write_text("")
    monkeypatch.setattr(upscaler, "SEEDVR2_PATH", str(tmp_path))
    monkeypatch.setattr(upscaler, "HARDWARE", {"nvidia": False})
    assert "seedvr2" not in upscaler.engines()
    monkeypatch.setattr(upscaler, "HARDWARE", {"nvidia": True})
    assert "seedvr2" in upscaler.engines()


def test_rtx_size_reaches_the_side_up_to_4x():
    assert upscaler.rtx_size(1280, 720, 1080) == (1920, 1080)
    assert upscaler.rtx_size(360, 640, 2160) == (1440, 2560)


# imita a linha de comando do SeedVR2: grava <entrada>.mp4 sem áudio na pasta de --output
FAKE_SEEDVR2 = '''
import pathlib, subprocess, sys
src, out, side = sys.argv[1], sys.argv[sys.argv.index("--output") + 1], sys.argv[sys.argv.index("--resolution") + 1]
print("Chunk 1/1: 1 new + 0 context frames")
subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-an", "-vf", f"scale=-2:{side}",
                str(pathlib.Path(out) / (pathlib.Path(src).stem + ".mp4"))], check=True)
'''


def test_seedvr2_output_keeps_the_audio(service, monkeypatch, tmp_path):
    cli = tmp_path / "seed"
    cli.mkdir()
    (cli / "inference_cli.py").write_text(FAKE_SEEDVR2)
    monkeypatch.setattr(upscaler, "SEEDVR2_PATH", str(cli))
    monkeypatch.setattr(upscaler, "HARDWARE", {"nvidia": True})
    op = {"op": "upscale", "engine": "seedvr2", "height": 1080, "sharpen": False}
    cut = {"op": "cut", "segments": [{"start": 0, "end": 1}]}
    e, job = _run(service, {"summary": "", "ops": [cut, op]})
    assert job["status"] == "completed", job.get("error_message")
    _, kinds = _probe(e["output_path"])
    assert kinds["video"]["height"] == 1080 and "audio" in kinds
    assert [p.name for p in Path(e["output_path"]).parent.iterdir()] == [Path(e["output_path"]).name]


@pytest.mark.parametrize("engine", ["lanczos", "realesrgan"])
def test_dvd_pixels_are_not_stretched(service, engine):
    src = service[5]                  # 720x480 com pixel 32:27, como um DVD 16:9
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=720x480:rate=25:duration=2",
                    "-vf", "setsar=32/27", "-pix_fmt", "yuv420p", str(src)], check=True)
    op = {"op": "upscale", "engine": engine, "height": 1080, "sharpen": False}
    cut = {"op": "cut", "segments": [{"start": 0, "end": 1}]}
    e, job = _run(service, {"summary": "", "ops": [cut, op]})
    assert job["status"] == "completed", job.get("error_message")
    video = _probe(e["output_path"])[1]["video"]
    assert video["height"] == 1080 and abs(video["width"] - 1920) <= 6


def test_mpeg2_dvd_source_upscales(service):
    src = service[5]                  # MPEG-2 entrelaçado com áudio MP2, como num .mpg de DVD
    mpg = src.with_suffix(".mpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=720x480:rate=30000/1001:duration=3",
                    "-f", "lavfi", "-i", "sine=duration=3", "-vf", "setsar=8/9,setfield=tff", "-c:v", "mpeg2video",
                    "-flags", "+ilme+ildct", "-c:a", "mp2", "-f", "dvd", str(mpg)], check=True)
    mpg.replace(src)                  # o ffmpeg reconhece o formato pelo conteúdo
    op = {"op": "upscale", "engine": "realesrgan", "height": 1080, "sharpen": False}
    cut = {"op": "cut", "segments": [{"start": 1, "end": 2}]}
    e, job = _run(service, {"summary": "", "ops": [cut, op]})
    assert job["status"] == "completed", job.get("error_message")
    dur, kinds = _probe(e["output_path"])
    assert kinds["video"]["height"] == 1080 and "audio" in kinds and 0.8 < dur < 1.3
