# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Super-resolution service: upscales a video file, one at a time.

Real-ESRGAN and Real-CUGAN (frame by frame) are always included. RTX Video Super Resolution and SeedVR2 only exist
if the image was built with them and there is an NVIDIA card (see `engines()`).

Only the compose internal network reaches it. It only reads and writes inside VIDEOS_PATH/.edits (intermediate
files that the indexer prepares); cuts, subtitles and final size remain with the indexer.

  GET    /health      engines this service runs and the card it sees
  POST   /run         {engine, src, dst, side}  -> {id}   (src: video or still image)
  GET    /run/<id>    {status: running|done|failed|canceled, progress, error}
  DELETE /run/<id>    cancels
"""

from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
MODELS_PATH = os.environ.get("MODELS_PATH", "/models")
PORT = int(os.environ.get("PORT", "9100"))
TILE_GPU = int(os.environ.get("UPSCALE_TILE", "512"))
TILE_CPU = 256
PAD = 16
SEEDVR2_PATH = os.environ.get("SEEDVR2_PATH", "/opt/seedvr2")
# Tuning for 12 GB cards (part of the model stays in RAM, VAE in blocks). UPSCALE_SEEDVR2_ARGS replaces it.
SEEDVR2_ARGS = ("--batch_size 5 --chunk_size 45 --temporal_overlap 3 --blocks_to_swap 32 --swap_io_components "
                "--dit_offload_device cpu --vae_offload_device cpu --vae_encode_tiled --vae_decode_tiled")

_ESRGAN = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
# `bytes`: the projects do not publish hashes; the size blocks an incomplete or swapped download.
MODELS = {
    "realesrgan":       {"file": "realesr-general-x4v3.pth", "url": _ESRGAN + "realesr-general-x4v3.pth", "bytes": 4885111},
    "realesrgan_anime": {"file": "realesr-animevideov3.pth", "url": _ESRGAN + "realesr-animevideov3.pth", "bytes": 2504012},
    "realcugan":        {"file": "up2x-latest-conservative.pth", "zip": True, "bytes": 54001450,
                         "url": "https://github.com/bilibili/ailab/releases/download/Real-CUGAN/updated_weights.zip"},
}


class Canceled(Exception):
    pass


def fetch_model(engine: str) -> str:
    """Path of the weight, downloading it the first time."""
    m = MODELS[engine]
    dest = Path(MODELS_PATH) / m["file"]
    if dest.exists():
        return str(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        got = Path(tmp) / "download"
        print(f"Downloading {m['url']}", flush=True)
        urllib.request.urlretrieve(m["url"], got)
        if got.stat().st_size != m["bytes"]:
            raise RuntimeError(f"model download has an unexpected size ({got.stat().st_size} bytes)")
        if m.get("zip"):
            with zipfile.ZipFile(got) as z:
                member = next((n for n in z.namelist() if n.rsplit("/", 1)[-1] == m["file"]), None)
                if not member:
                    raise RuntimeError(f"{m['file']} is not in the model package")
                got.write_bytes(z.read(member))     # the destination name is ours: nothing extracted by the zip path
        os.replace(got, dest)
    return str(dest)


def hardware() -> dict:
    try:
        import torch
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            return {"nvidia": True, "name": p.name, "vram_gb": round(p.total_memory / 1024 ** 3, 1)}
    except Exception as exc:      # an incompatible driver cannot bring the service down: falls back to CPU
        print(f"GPU unavailable: {exc}", flush=True)
    return {"nvidia": False, "name": "", "vram_gb": 0}


def has_ngx() -> bool:
    """RTX VSR needs the driver's libnvidia-ngx, which "headless" installs do not ship."""
    try:
        ctypes.CDLL("libnvidia-ngx.so.1")
        return True
    except OSError:
        return False


def engines() -> list[str]:
    """What this container runs now. The extras depend on the image and the card."""
    found = list(MODELS)
    if HARDWARE.get("nvidia"):
        if importlib.util.find_spec("nvvfx") and has_ngx():
            found.append("rtx_vsr")
        if (Path(SEEDVR2_PATH) / "inference_cli.py").is_file():
            found.append("seedvr2")
    return found


def rtx_size(width: int, height: int, side: int) -> tuple[int, int]:
    """Size requested from RTX VSR: the shorter side at `side`, up to 4x, with even sides."""
    scale = min(4.0, max(1.0, side / min(width, height))) if side else 2.0
    return int(round(width * scale / 2)) * 2, int(round(height * scale / 2)) * 2


def rtx_model(side: int):
    """RTX VSR `make`: the card upscales the whole frame straight to the final size."""
    def make(width: int, height: int):
        import numpy as np
        import torch
        from nvvfx import VideoSuperRes

        out_w, out_h = rtx_size(width, height, side)
        sr = VideoSuperRes(quality=VideoSuperRes.QualityLevel.HIGH)
        sr.output_width, sr.output_height = out_w, out_h
        sr.load()

        def fn(frame):
            x = torch.from_numpy(np.array(frame)).cuda().permute(2, 0, 1).float() / 255.0
            y = torch.from_dlpack(sr.run(x.contiguous()).image).clone()   # the buffer is reused on the next frame
            torch.cuda.current_stream().synchronize()
            return (y.permute(1, 2, 0).clamp(0, 1) * 255.0).round().byte().cpu().numpy()

        return fn, out_w, out_h
    return make


def tiled_model(run, scale: int, tile: int):
    """`make` of the image models (fixed scale, in blocks)."""
    return lambda w, h: (lambda frame: upscale_frame(frame, run, scale, tile), w * scale, h * scale)


def load_model(engine: str):
    """(function that upscales a uint8 RGB block, scale, block size)."""
    import numpy as np
    import torch
    from spandrel import ImageModelDescriptor, ModelLoader

    model = ModelLoader().load_from_file(fetch_model(engine))
    if not isinstance(model, ImageModelDescriptor):
        raise RuntimeError("the file is not an image model")
    gpu = torch.cuda.is_available()
    half = gpu and model.supports_half
    model.eval()
    if gpu:
        model.cuda()
    if half:
        model.half()

    def run(tile):
        x = torch.from_numpy(np.ascontiguousarray(tile)).permute(2, 0, 1).unsqueeze(0)
        x = (x.cuda() if gpu else x)
        x = (x.half() if half else x.float()) / 255.0
        with torch.inference_mode():
            y = model(x)
        return (y.squeeze(0).permute(1, 2, 0).float().clamp(0, 1) * 255.0).round().byte().cpu().numpy()

    return run, model.scale, TILE_GPU if gpu else TILE_CPU


def upscale_frame(frame, run, scale: int, tile: int, pad: int = PAD):
    """Upscales in overlapping blocks (memory does not grow with the resolution)."""
    import numpy as np

    h, w = frame.shape[:2]
    out = np.empty((h * scale, w * scale, 3), dtype=np.uint8)
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(w, x + tile + pad), min(h, y + tile + pad)
            big = run(frame[y0:y1, x0:x1])
            bw, bh = min(tile, w - x) * scale, min(tile, h - y) * scale
            ox, oy = (x - x0) * scale, (y - y0) * scale
            out[y * scale:y * scale + bh, x * scale:x * scale + bw] = big[oy:oy + bh, ox:ox + bw]
    return out


def probe(src: str) -> tuple[int, int, str, float]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,avg_frame_rate:format=duration", "-of", "json", src],
                       capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout or "{}")
    s = d["streams"][0]
    num, _, den = str(s.get("avg_frame_rate") or "").partition("/")
    fps = float(num) / float(den or 1) if float(num or 0) > 0 and float(den or 1) > 0 else 30.0
    return int(s["width"]), int(s["height"]), f"{fps:.6f}", float(d["format"]["duration"])


def process(src: str, dst: str, make, side: int, progress, canceled) -> None:
    """Decodes frames with ffmpeg, upscales and encodes. The audio is copied from the input file.
    `make(width, height)` returns (function that upscales a frame, output width and height)."""
    import numpy as np

    width, height, fps, duration = probe(src)
    enlarge, out_w, out_h = make(width, height)
    total = max(1, round(duration * float(fps)))
    size = width * height * 3
    # fixed-scale model (2x, 4x): reduces right at the output to the requested side
    vf = []
    if side and min(out_w, out_h) > side:
        vf = ["-vf", f"scale=w='if(gte(iw,ih),-2,{side})':h='if(gte(iw,ih),{side},-2)':flags=lanczos"]
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", src, "-map", "0:v:0", "-vf", f"fps={fps}",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc = None
    try:
        with tempfile.TemporaryFile() as err:
            enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                    "-s", f"{out_w}x{out_h}", "-r", fps, "-i", "-", "-i", src, "-map", "0:v", "-map", "1:a?",
                                    *vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p",
                                    "-c:a", "copy", dst], stdin=subprocess.PIPE, stderr=err)
            done = 0
            while True:
                if canceled():
                    raise Canceled()
                raw = dec.stdout.read(size)
                if len(raw) < size:
                    break
                frame = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
                enc.stdin.write(enlarge(frame).tobytes())
                done += 1
                progress(min(99.0, done / total * 100.0))
            enc.stdin.close()
            if dec.wait() != 0 or enc.wait() != 0 or not done:
                err.seek(0)
                raise RuntimeError("ffmpeg failed while upscaling: " + err.read().decode(errors="replace")[-300:])
    finally:
        for p in (dec, enc):
            if p and p.poll() is None:
                p.kill()
                p.wait()


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def process_image(src: str, dst: str, make, side: int) -> None:
    """Upscales a still image and writes PNG."""
    import numpy as np

    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", src], capture_output=True, text=True, timeout=60)
    width, height = (int(v) for v in r.stdout.strip().split(",")[:2])
    dec = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", src, "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=300)
    if len(dec.stdout) < width * height * 3:
        raise RuntimeError("ffmpeg could not read the image")
    enlarge, out_w, out_h = make(width, height)
    frame = np.frombuffer(dec.stdout[:width * height * 3], np.uint8).reshape(height, width, 3)
    vf = []
    if side and min(out_w, out_h) > side:
        vf = ["-vf", f"scale=w='if(gte(iw,ih),-2,{side})':h='if(gte(iw,ih),{side},-2)':flags=lanczos"]
    enc = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                          f"{out_w}x{out_h}", "-i", "-", *vf, "-frames:v", "1", dst],
                         input=enlarge(frame).tobytes(), capture_output=True, timeout=600)
    if enc.returncode != 0:
        raise RuntimeError("ffmpeg failed to write the image")


def run_seedvr2(src: str, dst: str, side: int, progress, canceled) -> None:
    """SeedVR2 through the project's own command line. It does not carry the audio: that is added afterwards, copied."""
    with tempfile.TemporaryDirectory(dir=Path(dst).parent) as tmp:
        cmd = [sys.executable, str(Path(SEEDVR2_PATH) / "inference_cli.py"), src, "--output", tmp,
               "--output_format", "mp4", "--video_backend", "ffmpeg", "--resolution", str(side or 1080),
               "--model_dir", str(Path(MODELS_PATH) / "seedvr2"),
               *shlex.split(os.environ.get("UPSCALE_SEEDVR2_ARGS") or SEEDVR2_ARGS)]
        log = Path(tmp) / "seedvr2.log"
        with open(log, "wb") as out:
            proc = subprocess.Popen(cmd, cwd=tmp, stdout=out, stderr=subprocess.STDOUT,
                                    env={**os.environ, "PYTHONUNBUFFERED": "1"}, start_new_session=True)
        try:
            while proc.poll() is None:
                if canceled():
                    raise Canceled()
                chunks = re.findall(r"Chunk (\d+)/(\d+)", log.read_text(errors="replace"))
                if chunks:
                    i, n = map(int, chunks[-1])
                    progress(min(99.0, (i - 1) / max(1, n) * 100.0))
                time.sleep(1)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        video = Path(tmp) / f"{Path(src).stem}.mp4"
        if proc.returncode != 0 or not video.is_file():
            tail = log.read_text(errors="replace")
            print(tail[-4000:], flush=True)
            oom = "out of memory" in tail.lower()
            raise RuntimeError("SeedVR2 ran out of GPU memory (adjust UPSCALE_SEEDVR2_ARGS)" if oom
                               else "SeedVR2 falhou: " + tail.strip()[-300:])
        mux = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", src, "-map", "0:v",
                              "-map", "1:a?", "-c", "copy", dst], capture_output=True, text=True, timeout=1800)
        if mux.returncode != 0:
            raise RuntimeError("ffmpeg failed to join the audio: " + mux.stderr[-300:])


# ── HTTP ─────────────────────────────────────────────────────────────────────

RUNS: dict[str, dict] = {}
_busy = threading.Lock()


def inside_edits(path) -> str | None:
    root = (Path(VIDEOS_PATH) / ".edits").resolve()
    p = Path(str(path or "")).resolve()
    return str(p) if root in p.parents else None


def work(run_id: str, engine: str, src: str, dst: str, side: int) -> None:
    state = RUNS[run_id]
    report, canceled = lambda p: state.update(progress=p), lambda: state["cancel"]
    still = Path(src).suffix.lower() in IMAGE_EXTS

    def apply(make):
        if still:
            process_image(src, dst, make, side)
        else:
            process(src, dst, make, side, report, canceled)

    try:
        if engine == "seedvr2":
            run_seedvr2(src, dst, side, report, canceled)
        elif engine == "rtx_vsr":
            apply(rtx_model(side))
        else:
            run, scale, tile = load_model(engine)
            while True:
                try:
                    apply(tiled_model(run, scale, tile))
                    break
                except Exception as exc:
                    if "out of memory" not in str(exc).lower() or tile <= 128:
                        raise
                    tile //= 2
                    print(f"Out of GPU memory: retrying with {tile}px blocks", flush=True)
                    import torch
                    torch.cuda.empty_cache()
        state.update(status="done", progress=100.0)
    except Canceled:
        state.update(status="canceled")
    except Exception as exc:
        print(f"Failed: {exc}", flush=True)
        state.update(status="failed", error=str(exc)[-300:])
    finally:
        if state["status"] != "done":
            Path(dst).unlink(missing_ok=True)
        try:                              # gives the VRAM back to Whisper and Ollama
            run = None
            import gc
            import torch
            gc.collect()
            torch.cuda.empty_cache()
        except Exception:
            pass
        _busy.release()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _run(self) -> dict | None:
        return RUNS.get(self.path.removeprefix("/run/"))

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"engines": engines(), "hardware": HARDWARE, "images": True})
        state = self._run()
        if not state:
            return self._send(404, {"error": "not_found"})
        self._send(200, {k: v for k, v in state.items() if k != "cancel"})

    def do_POST(self):
        if self.path != "/run":
            return self._send(404, {"error": "not_found"})
        try:
            d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000)))
            engine, side = d["engine"], int(d.get("side") or 0)
            src, dst = inside_edits(d["src"]), inside_edits(d["dst"])
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "bad_request"})
        if engine not in engines() or not src or not dst or not Path(src).is_file() \
                or (engine == "seedvr2" and Path(src).suffix.lower() in IMAGE_EXTS):
            return self._send(400, {"error": "bad_request"})
        if not _busy.acquire(blocking=False):
            return self._send(409, {"error": "busy"})
        run_id = uuid.uuid4().hex
        RUNS.clear()                     # one at a time: only the current one matters
        RUNS[run_id] = {"status": "running", "progress": 0.0, "error": "", "cancel": False}
        threading.Thread(target=work, args=(run_id, engine, src, dst, side), daemon=True).start()
        self._send(202, {"id": run_id})

    def do_DELETE(self):
        state = self._run()
        if not state:
            return self._send(404, {"error": "not_found"})
        state["cancel"] = True
        self._send(200, {"ok": True})

    def log_message(self, *args):        # the progress queries would fill the log
        pass


HARDWARE: dict = {"nvidia": False, "name": "", "vram_gb": 0}

if __name__ == "__main__":
    HARDWARE.update(hardware())
    print(f"Upscaler on :{PORT} ({HARDWARE['name'] or 'CPU'})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
