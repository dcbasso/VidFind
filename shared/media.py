# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Nomes seguros, ffprobe e escolha de resoluções: usado pelo web (upload, inbox) e pelo downloader."""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path

from shared.db import get_setting


def sanitize_rel_folder(folder: str) -> str:
    parts = [p.strip() for p in re.split(r"[\\/]+", (folder or "").strip()) if p.strip()]
    clean = []
    for p in parts:
        if p in (".", "..") or p.startswith("."):
            continue
        safe = re.sub(r"[^A-Za-z0-9 _.-]", "_", p).strip()
        if safe:
            clean.append(safe)
    return "/".join(clean)


def sanitize_filename(filename: str) -> str:
    name = Path(filename or "video.mp4").name
    safe = re.sub(r"[^A-Za-z0-9 _.-]", "_", name).strip()
    if not safe or safe.startswith("."):
        safe = f"video_{uuid.uuid4().hex[:8]}.mp4"
    return safe


def run_ffprobe(video_file: Path) -> dict | None:
    """JSON completo do ffprobe (formato e todas as faixas), ou None se o arquivo não puder ser lido."""
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "quiet", "-print_format", "json",
                "-show_format", "-show_streams", str(video_file),
            ],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return json.loads(proc.stdout)
    except Exception:
        return None


def probe_video(video_file: Path) -> dict | None:
    """Resumo com o primeiro vídeo e o primeiro áudio; a ficha completa está em shared/tech.py."""
    probe = run_ffprobe(video_file)
    if not probe:
        return None

    fmt = probe.get("format", {})
    streams = probe.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    def _fps(stream):
        raw = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
        if not raw or raw == "0/0":
            return None
        num, _, den = raw.partition("/")
        try:
            return round(float(num) / float(den), 2) if den and float(den) else float(num)
        except (ValueError, ZeroDivisionError):
            return None

    result = {
        "file_name":   video_file.name,
        "size":        video_file.stat().st_size if video_file.exists() else None,
        "duration":    float(fmt.get("duration")) if fmt.get("duration") else None,
        "bit_rate":    int(fmt.get("bit_rate")) if fmt.get("bit_rate") else None,
        "format_name": fmt.get("format_long_name"),
        "video": None,
        "audio": None,
    }
    if video_stream:
        result["video"] = {
            "codec":    video_stream.get("codec_long_name") or video_stream.get("codec_name"),
            "width":    video_stream.get("width"),
            "height":   video_stream.get("height"),
            "fps":      _fps(video_stream),
            "bit_rate": int(video_stream["bit_rate"]) if video_stream.get("bit_rate") else None,
            "pix_fmt":  video_stream.get("pix_fmt"),
        }
    if audio_stream:
        result["audio"] = {
            "codec":       audio_stream.get("codec_long_name") or audio_stream.get("codec_name"),
            "sample_rate": audio_stream.get("sample_rate"),
            "channels":    audio_stream.get("channels"),
            "bit_rate":    int(audio_stream["bit_rate"]) if audio_stream.get("bit_rate") else None,
        }
    return result


def available_downscales(height: int | None) -> list[str]:
    """Return allowed conversion targets (never upscale; always allow 720p web proxy)."""
    if not height:
        return ["1080p", "720p"]
    opts = []
    if height >= 2160:
        opts.append("4k")
    if height >= 1080:
        opts.append("1080p")
    opts.append("720p")
    return opts


def ensure_proxy_resolution(resolutions: list[str], height: int | None) -> list[str]:
    """Guarantee at least one web-friendly proxy (720p or 1080p)."""
    allowed = available_downscales(height)
    selected = [r for r in resolutions if r in allowed]
    if not any(r in ("720p", "1080p") for r in selected):
        default_proxy = get_setting("default_proxy_resolution", "720p")
        if default_proxy in allowed:
            selected.append(default_proxy)
        else:
            selected.append("720p")
    return selected
