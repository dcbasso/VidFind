# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Upscaling: catálogo de motores, estado de cada um neste servidor e escolha do "Automático".

Comum ao web e ao indexer. Motor novo = uma entrada em ENGINES e a execução dele no worker. Enquanto
`implemented` for False ele aparece na tela (com o que exige), mas não pode ser escolhido. Os motores
com `service` rodam no container opcional `upscaler`: sem ele, ficam como "não instalado".
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request

HEIGHTS = (1080, 1440, 2160, 4320)  # FHD, 2K, 4K, 8K; lado menor da saída: 1080p vale para vídeo deitado e em pé
CONTENTS = ("real", "drawing")
AUTO = "auto"
FALLBACK = "lanczos"
# os que ampliam uma imagem parada (o SeedVR2 só trabalha com vídeo)
IMAGE_ENGINES = ("lanczos", "realesrgan", "realesrgan_anime", "realcugan", "rtx_vsr")
IMAGE_FACTORS = (2, 3, 4)
IMAGE_MAX_SIDE = 7680

# cpu: roda sem placa de vídeo. min_vram: GB exigidos numa NVIDIA (None = não usa placa).
# auto: prioridade na escolha automática (0 = só se a pessoa pedir: IA pesada ou lenta).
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
    """Placa NVIDIA visível para o container (nome e VRAM). Sem `nvidia-smi` = sem GPU."""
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
    """Fala com o serviço `upscaler`. Levanta OSError se ele não estiver configurado ou não responder."""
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
    """"nvidia", "cpu" ou None (este hardware não roda). Placas de "12 GB" informam um pouco menos."""
    if engine["min_vram"] and hw.get("nvidia") and hw.get("vram_gb", 0) >= engine["min_vram"] - 0.5:
        return "nvidia"
    return "cpu" if engine["cpu"] else None


def catalog(hw: dict, disabled, service=()) -> list[dict]:
    """Todos os motores com o estado neste servidor. `status`: ready, disabled_admin, needs_gpu,
    low_vram, coming_soon (o hardware serve, mas o VidFind ainda não o executa) ou not_installed
    (falta subir o serviço `upscaler`). `service`: motores que o serviço no ar executa."""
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
    """Motor que vai rodar. Pedido explícito: ele mesmo, ou None se não estiver disponível.
    Sem pedido (`auto`): o padrão do admin, se servir para o conteúdo; senão o melhor disponível.
    IA só entra sozinha com placa NVIDIA: na CPU ela é lenta demais para acontecer sem a pessoa pedir."""
    ready = {e["id"]: e for e in catalog(hw, disabled, service) if e["status"] == "ready"}
    if choice and choice != AUTO:
        return choice if choice in ready else None
    if default in ready and content in ready[default]["content"]:
        return default
    fits = [e for e in ready.values() if content in e["content"] and ENGINES[e["id"]]["auto"]
            and (e["runs_on"] == "nvidia" or e["min_vram"] is None)]
    return max(fits, key=lambda e: ENGINES[e["id"]]["auto"])["id"] if fits else FALLBACK


def source_side(width: int | None, height: int | None, vertical: str | None = None) -> int:
    """Lado menor do que será ampliado (o recorte 9:16 usa só o miolo da imagem)."""
    if not width or not height:
        return 0
    if vertical == "crop":
        return int(min(width, height * 9 / 16))
    return min(width, height)
