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
