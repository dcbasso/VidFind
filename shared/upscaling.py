# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Upscaling: engine catalog, state of each one on this server and the "Automatic" choice.

Common to web and the indexer. A new engine = one entry in ENGINES and its execution in the worker. While
`implemented` is False it shows on screen (with what it requires), but cannot be chosen. Those
with `service` run in the optional `upscaler` container: without it they stay as "not installed".
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request

HEIGHTS = (1080, 1440, 2160, 4320)  # FHD, 2K, 4K, 8K; shorter side of the output: 1080p applies to landscape and upright video
CONTENTS = ("real", "drawing")
AUTO = "auto"
FALLBACK = "lanczos"
# those that upscale a still image (SeedVR2 only works with video)
IMAGE_ENGINES = ("lanczos", "realesrgan", "realesrgan_anime", "realcugan", "rtx_vsr")
IMAGE_FACTORS = (2, 3, 4)
IMAGE_MAX_SIDE = 7680

# cpu: runs without a video card. min_vram: GB required on an NVIDIA card (None = does not use the card).
# auto: priority in the automatic choice (0 = only if the person asks: heavy or slow AI).
ENGINES = {
    "lanczos":          {"content": CONTENTS,    "cpu": True,  "min_vram": None, "auto": 1,  "implemented": True},
    "realesrgan":       {"content": ("real",),    "cpu": True,  "min_vram": 4,    "auto": 10, "implemented": True, "service": True},
    "realesrgan_anime": {"content": ("drawing",), "cpu": True,  "min_vram": 4,    "auto": 10, "implemented": True, "service": True},
    "realcugan":        {"content": ("drawing",), "cpu": True,  "min_vram": 4,    "auto": 0,  "implemented": True, "service": True},
    "seedvr2":          {"content": ("real",),    "cpu": False, "min_vram": 12,   "auto": 0,  "implemented": True, "service": True},
    "flashvsr":         {"content": ("real",),    "cpu": False, "min_vram": 12,   "auto": 0,  "implemented": False},
    "rtx_vsr":          {"content": ("real",),    "cpu": False, "min_vram": 6,    "auto": 20, "implemented": True, "service": True},
}


def detect_hardware() -> dict:
    """NVIDIA card visible to the container (name and VRAM). No `nvidia-smi` = no GPU."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=30)
        best = max((line.rsplit(",", 1) for line in r.stdout.splitlines() if "," in line),
                   key=lambda p: float(p[1]), default=None) if r.returncode == 0 else None
        if best:
            return {"nvidia": True, "name": best[0].strip(), "vram_gb": round(float(best[1]) / 1024, 1)}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {"nvidia": False, "name": "", "vram_gb": 0}


def call(method: str, path: str, body: dict | None = None, timeout: float = 10) -> dict:
    """Talks to the `upscaler` service. Raises OSError if it is not configured or does not answer."""
    base = os.environ.get("UPSCALER_URL", "").rstrip("/")
    if not base:
        raise OSError("UPSCALER_URL não configurado")
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def service_health() -> dict | None:
    try:
        return call("GET", "/health", timeout=2)
    except (OSError, ValueError):
        return None


def parse_disabled(raw: str | None) -> list[str]:
    try:
        ids = json.loads(raw or "[]")
    except ValueError:
        return []
    return [i for i in ids if i in ENGINES and i != FALLBACK] if isinstance(ids, list) else []


def _runs_on(engine: dict, hw: dict) -> str | None:
    """"nvidia", "cpu" or None (this hardware does not run it). "12 GB" cards report a little less."""
    if engine["min_vram"] and hw.get("nvidia") and hw.get("vram_gb", 0) >= engine["min_vram"] - 0.5:
        return "nvidia"
    return "cpu" if engine["cpu"] else None


def catalog(hw: dict, disabled, service=()) -> list[dict]:
    """All engines with their state on this server. `status`: ready, disabled_admin, needs_gpu,
    low_vram, coming_soon (the hardware is fine, but VidFind does not run it yet) or not_installed
    (the `upscaler` service still needs to be started). `service`: engines the running service executes."""
    out = []
    for key, e in ENGINES.items():
        runs = _runs_on(e, hw)
        if key in disabled:
            status = "disabled_admin"
        elif runs is None:
            status = "low_vram" if hw.get("nvidia") else "needs_gpu"
        elif not e["implemented"]:
            status = "coming_soon"
        elif e.get("service") and key not in service:
            status = "not_installed"
        else:
            status = "ready"
        out.append({"id": key, "content": list(e["content"]), "cpu": e["cpu"], "min_vram": e["min_vram"],
                    "implemented": e["implemented"], "runs_on": runs, "status": status})
    return out


def resolve(choice: str | None, default: str, content: str, hw: dict, disabled, service=()) -> str | None:
    """Engine that will run. Explicit request: that one, or None if it is not available.
    Without a request (`auto`): the admin default, if it works for the content; otherwise the best available.
    AI only gets in by itself with an NVIDIA card: on the CPU it is too slow to happen without the person asking."""
    ready = {e["id"]: e for e in catalog(hw, disabled, service) if e["status"] == "ready"}
    if choice and choice != AUTO:
        return choice if choice in ready else None
    if default in ready and content in ready[default]["content"]:
        return default
    fits = [e for e in ready.values() if content in e["content"] and ENGINES[e["id"]]["auto"]
            and (e["runs_on"] == "nvidia" or e["min_vram"] is None)]
    return max(fits, key=lambda e: ENGINES[e["id"]]["auto"])["id"] if fits else FALLBACK


def source_side(width: int | None, height: int | None, vertical: str | None = None) -> int:
    """Shorter side of what will be upscaled (the 9:16 crop uses only the middle of the image)."""
    if not width or not height:
        return 0
    if vertical == "crop":
        return int(min(width, height * 9 / 16))
    return min(width, height)
