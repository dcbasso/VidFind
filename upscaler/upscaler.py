# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Serviço de super-resolução: amplia um arquivo de vídeo quadro a quadro, um por vez.

Só a rede interna do compose o alcança. Ele só lê e grava dentro de VIDEOS_PATH/.edits (arquivos
intermediários que o indexer prepara); cortes, legenda e tamanho final continuam com o indexer.

  GET    /health      motores que este serviço executa e a placa que ele enxerga
  POST   /run         {engine, src, dst, side}  -> {id}
  GET    /run/<id>    {status: running|done|failed|canceled, progress, error}
  DELETE /run/<id>    cancela
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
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

_ESRGAN = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
# `bytes`: os projetos não publicam hash; o tamanho barra download incompleto ou trocado.
MODELS = {
    "realesrgan":       {"file": "realesr-general-x4v3.pth", "url": _ESRGAN + "realesr-general-x4v3.pth", "bytes": 4885111},
    "realesrgan_anime": {"file": "realesr-animevideov3.pth", "url": _ESRGAN + "realesr-animevideov3.pth", "bytes": 2504012},
    "realcugan":        {"file": "up2x-latest-conservative.pth", "zip": True, "bytes": 54001450,
                         "url": "https://github.com/bilibili/ailab/releases/download/Real-CUGAN/updated_weights.zip"},
}


class Canceled(Exception):
    pass


def fetch_model(engine: str) -> str:
    """Caminho do peso, baixando na primeira vez."""
    m = MODELS[engine]
    dest = Path(MODELS_PATH) / m["file"]
    if dest.exists():
        return str(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        got = Path(tmp) / "download"
        print(f"Baixando {m['url']}", flush=True)
        urllib.request.urlretrieve(m["url"], got)
        if got.stat().st_size != m["bytes"]:
            raise RuntimeError(f"download do modelo com tamanho inesperado ({got.stat().st_size} bytes)")
        if m.get("zip"):
            with zipfile.ZipFile(got) as z:
                member = next((n for n in z.namelist() if n.rsplit("/", 1)[-1] == m["file"]), None)
                if not member:
                    raise RuntimeError(f"{m['file']} não está no pacote do modelo")
                got.write_bytes(z.read(member))     # o nome de destino é nosso: nada de extrair por caminho do zip
        os.replace(got, dest)
    return str(dest)


def hardware() -> dict:
    try:
        import torch
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            return {"nvidia": True, "name": p.name, "vram_gb": round(p.total_memory / 1024 ** 3, 1)}
    except Exception as exc:      # driver incompatível não pode derrubar o serviço: cai para CPU
        print(f"GPU indisponível: {exc}", flush=True)
    return {"nvidia": False, "name": "", "vram_gb": 0}


def load_model(engine: str):
    """(função que amplia um bloco RGB uint8, escala, tamanho do bloco)."""
    import numpy as np
    import torch
    from spandrel import ImageModelDescriptor, ModelLoader

    model = ModelLoader().load_from_file(fetch_model(engine))
    if not isinstance(model, ImageModelDescriptor):
        raise RuntimeError("o arquivo não é um modelo de imagem")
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
    """Amplia em blocos com sobreposição (a memória não cresce com a resolução)."""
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


def process(src: str, dst: str, run, scale: int, tile: int, side: int, progress, canceled) -> None:
    """Decodifica quadros com ffmpeg, amplia e codifica. O áudio vai copiado do arquivo de entrada."""
    import numpy as np

    width, height, fps, duration = probe(src)
    out_w, out_h = width * scale, height * scale
    total = max(1, round(duration * float(fps)))
    size = width * height * 3
    # o modelo tem escala fixa (2x, 4x): reduz já na saída para o lado pedido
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
                enc.stdin.write(upscale_frame(frame, run, scale, tile).tobytes())
                done += 1
                progress(min(99.0, done / total * 100.0))
            enc.stdin.close()
            if dec.wait() != 0 or enc.wait() != 0 or not done:
                err.seek(0)
                raise RuntimeError("ffmpeg falhou na ampliação: " + err.read().decode(errors="replace")[-300:])
    finally:
        for p in (dec, enc):
            if p and p.poll() is None:
                p.kill()
                p.wait()


# ── HTTP ─────────────────────────────────────────────────────────────────────

RUNS: dict[str, dict] = {}
_busy = threading.Lock()


def inside_edits(path) -> str | None:
    root = (Path(VIDEOS_PATH) / ".edits").resolve()
    p = Path(str(path or "")).resolve()
    return str(p) if root in p.parents else None


def work(run_id: str, engine: str, src: str, dst: str, side: int) -> None:
    state = RUNS[run_id]
    try:
        run, scale, tile = load_model(engine)
        while True:
            try:
                process(src, dst, run, scale, tile, side, lambda p: state.update(progress=p), lambda: state["cancel"])
                break
            except Exception as exc:
                if "out of memory" not in str(exc).lower() or tile <= 128:
                    raise
                tile //= 2
                print(f"Sem memória na GPU: repetindo com blocos de {tile}px", flush=True)
                import torch
                torch.cuda.empty_cache()
        state.update(status="done", progress=100.0)
    except Canceled:
        state.update(status="canceled")
    except Exception as exc:
        print(f"Falha: {exc}", flush=True)
        state.update(status="failed", error=str(exc)[-300:])
    finally:
        if state["status"] != "done":
            Path(dst).unlink(missing_ok=True)
        try:                              # devolve a VRAM para o Whisper e o Ollama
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
            return self._send(200, {"engines": list(MODELS), "hardware": HARDWARE})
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
        if engine not in MODELS or not src or not dst or not Path(src).is_file():
            return self._send(400, {"error": "bad_request"})
        if not _busy.acquire(blocking=False):
            return self._send(409, {"error": "busy"})
        run_id = uuid.uuid4().hex
        RUNS.clear()                     # um por vez: só o atual interessa
        RUNS[run_id] = {"status": "running", "progress": 0.0, "error": "", "cancel": False}
        threading.Thread(target=work, args=(run_id, engine, src, dst, side), daemon=True).start()
        self._send(202, {"id": run_id})

    def do_DELETE(self):
        state = self._run()
        if not state:
            return self._send(404, {"error": "not_found"})
        state["cancel"] = True
        self._send(200, {"ok": True})

    def log_message(self, *args):        # a consulta de progresso encheria o log
        pass


HARDWARE: dict = {"nvidia": False, "name": "", "vram_gb": 0}

if __name__ == "__main__":
    HARDWARE.update(hardware())
    print(f"Upscaler em :{PORT} ({HARDWARE['name'] or 'CPU'})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
