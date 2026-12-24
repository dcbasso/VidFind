# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Perfis de conversão: validação contra listas fechadas e comando ffmpeg. Comum ao web, downloader e indexer.

O usuário escolhe valores, nunca parâmetros do ffmpeg. O job guarda uma cópia da configuração (`conversions`),
então editar ou apagar o perfil não muda o que já está na fila.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata

CODECS = ("h264", "h265")
HEIGHTS = (0, 2160, 1440, 1080, 720, 480)      # 0 = a do original
SPEEDS = ("fast", "medium", "slow")
FPS = (0, 30, 60)                              # 0 = o do original
AUDIO_KBPS = (96, 128, 192, 256, 320)
CRF_RANGE = (16, 34)
QUALITIES = {"h264": {"high": 19, "balanced": 22, "economy": 26}, "h265": {"high": 22, "balanced": 26, "economy": 30}}
MAX_PROFILES_PER_USER = 30
MAX_PER_VIDEO = 10
# Política do ambiente para perfis "Automático": auto = GPU no H.265 e CPU no H.264 (medido: no H.264 a GPU quase não
# ganha tempo e gera arquivos maiores); nvidia = GPU sempre que possível; cpu = arquivos menores.
DEVICES = ("auto", "nvidia", "cpu")
PROFILE_DEVICES = ("auto", "cpu", "gpu")
# NVENC: a escala de qualidade (cq) não equivale ao CRF e os presets têm outros nomes.
NVENC = {"h264": "h264_nvenc", "h265": "hevc_nvenc"}
NVENC_CQ_OFFSET = {"h264": 4, "h265": 4}     # medido por SSIM numa RTX 3060 (docs/GPU.md)
NVENC_PRESET = {"fast": "p3", "medium": "p5", "slow": "p7"}
CODEC_LABEL = {"h264": "H.264", "h265": "H.265"}

DEFAULT_SPEC = {"codec": "h264", "height": 720, "quality": "balanced", "crf": None, "speed": "medium", "fps": 0, "audio_kbps": 128, "device": "auto"}
# `token`: mantém a pasta e o nome que o VidFind sempre usou (720p/…_720p.mp4). Só perfis do sistema têm.
SYSTEM_PROFILES = {
    "web-720p": ("Web 720p", {**DEFAULT_SPEC, "token": "720p"}),
    "web-1080p": ("Web 1080p", {**DEFAULT_SPEC, "height": 1080, "token": "1080p"}),
    "web-4k": ("Web 4K", {**DEFAULT_SPEC, "height": 2160, "token": "4k"}),
    "h265-1080p": ("H.265 1080p", {**DEFAULT_SPEC, "codec": "h265", "height": 1080}),
}


class ConversionError(ValueError):
    """Entrada inválida; a mensagem é o código de erro da API."""


def clean_name(raw) -> str:
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not name or len(name) > 60 or re.search(r"[\x00-\x1f\x7f]", name):
        raise ConversionError("name_invalid")
    return name


def clean_spec(raw) -> dict:
    if not isinstance(raw, dict):
        raise ConversionError("spec_invalid")
    out = {}
    for key, allowed in (("codec", CODECS), ("height", HEIGHTS), ("quality", ("high", "balanced", "economy")),
                         ("speed", SPEEDS), ("fps", FPS), ("audio_kbps", AUDIO_KBPS), ("device", PROFILE_DEVICES)):
        v = raw.get(key, DEFAULT_SPEC[key])
        if isinstance(v, bool) or v not in allowed:
            raise ConversionError(f"{key}_invalid")
        out[key] = allowed[allowed.index(v)]    # 720.0 vira 720
    crf = raw.get("crf")
    if crf is not None and (type(crf) is not int or not CRF_RANGE[0] <= crf <= CRF_RANGE[1]):
        raise ConversionError("crf_invalid")
    out["crf"] = crf
    return out


def snapshot(profiles: list[dict]) -> list[dict]:
    """Cópia que vai no job. H.264 primeiro, do menor para o maior: o vídeo fica disponível no player mais cedo."""
    items = [{"profile_id": p["id"], "name": p["name"], "spec": p["spec"]} for p in profiles]
    return sorted(items, key=lambda c: (c["spec"]["codec"] != "h264", c["spec"]["height"] or 99999))


def effective(spec: dict, src_height: int | None, src_fps: float | None) -> dict:
    """O que será gerado de fato: nunca aumenta a altura nem o FPS do original. `height` 0 = sem redimensionar."""
    h = min(spec["height"], src_height) if spec["height"] and src_height else spec["height"]
    fps = spec["fps"] if spec["fps"] and (not src_fps or src_fps > spec["fps"] + 0.5) else 0
    crf = spec["crf"] if spec["crf"] is not None else QUALITIES[spec["codec"]][spec["quality"]]
    return {"codec": spec["codec"], "height": h, "crf": crf, "speed": spec["speed"], "fps": fps,
            "audio_kbps": spec["audio_kbps"]}


def resolve_device(pref: str, policy: str, force_cpu: bool, codec: str, gpu_codecs) -> tuple[str, str | None]:
    """Onde a conversão roda de fato ("cpu" ou "nvidia") e, se não for o que o perfil pediu, o motivo."""
    if force_cpu:
        return "cpu", "forced_cpu" if pref == "gpu" else None
    wants_gpu = pref == "gpu" or (pref == "auto" and (policy == "nvidia" or (policy == "auto" and codec == "h265")))
    if not wants_gpu:
        return "cpu", None
    if codec in gpu_codecs:
        return "nvidia", None
    return "cpu", "gpu_unavailable" if pref == "gpu" else None


def output_name(stem: str, video_id: int, name: str, eff: dict, pref: str = "auto") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()).strip("-")
    # "auto" fica fora do resumo: os nomes dos arquivos já gerados não mudam
    key = eff if pref == "auto" else {**eff, "device": pref}
    digest = hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()[:6]
    return f"{stem}_{(slug or 'perfil')[:40]}_v{video_id}-{digest}.mp4"


def video_args(eff: dict, device: str = "cpu") -> list[str]:
    """Codificador de vídeo (CPU ou NVENC), comum às conversões e aos cortes."""
    if device == "nvidia":
        video = ["-c:v", NVENC[eff["codec"]], "-preset", NVENC_PRESET[eff["speed"]], "-rc", "vbr", "-b:v", "0",
                 "-cq", str(eff["crf"] + NVENC_CQ_OFFSET[eff["codec"]])]
    else:
        video = ["-c:v", "libx264" if eff["codec"] == "h264" else "libx265", "-preset", eff["speed"], "-crf", str(eff["crf"])]
        if eff["codec"] == "h265":
            video += ["-x265-params", "log-level=error"]
    if eff["codec"] == "h265":
        video += ["-tag:v", "hvc1"]      # exigido pela Apple
    return video


def build_command(src: str, dst: str, eff: dict, device: str = "cpu") -> list[str]:
    # -2 e trunc: os codificadores exigem dimensões pares
    deint = "bwdif=mode=send_frame:deint=interlaced,"      # só quadros marcados como entrelaçados (DVD, TV)
    vf = f"scale=-2:'trunc(min({eff['height']},ih)/2)*2'" if eff["height"] else "scale='trunc(iw/2)*2':'trunc(ih/2)*2'"
    if eff["fps"]:
        vf += f",fps={eff['fps']}"
    return ["ffmpeg", "-y", "-nostdin", "-i", src, "-vf", deint + vf, *video_args(eff, device),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{eff['audio_kbps']}k", "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", dst]


def web_safe(path: str, codec: str | None) -> bool:
    """O arquivo toca em qualquer navegador atual? `codec` é o do ffprobe (nome curto ou longo)."""
    return path.lower().endswith((".mp4", ".mov")) and bool(re.search(r"h\.?264|\bavc", (codec or "").lower()))


def test_nvidia() -> dict:
    """Codifica alguns quadros de verdade: só ter a placa não basta (driver, biblioteca e container precisam ajudar)."""
    codecs, reason = [], ""
    for codec, encoder in NVENC.items():
        try:
            r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=0.3",
                                "-pix_fmt", "yuv420p", "-c:v", encoder, "-f", "null", "-"],
                               capture_output=True, text=True, errors="replace", timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            reason = reason or str(e)[:200]
            continue
        if r.returncode == 0:
            codecs.append(codec)
        else:
            reason = reason or re.sub(r"\[[^\]]*\]\s*", "", (r.stderr.strip().splitlines() or ["?"])[0])[:200]
    return {"available": bool(codecs), "codecs": codecs, "reason": "" if codecs else reason}
