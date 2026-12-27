# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Safe names, ffprobe and resolution choice: used by web (upload, inbox) and by the downloader."""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path

from shared.db import get_setting


# Audio goes into the same catalog as videos; what separates it is the extension. Only formats the browser plays.
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus"}
AUDIO_MIME = {".wav": "audio/wav", ".flac": "audio/flac", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
              ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}


def is_audio(path: str | None) -> bool:
    return Path(str(path or "")).suffix.lower() in AUDIO_EXTS


# An image is also a catalog item, with no worker steps. SVG is left out (it may carry script).
IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
IMAGE_EXTS = set(IMAGE_MIME)


def is_image(path: str | None) -> bool:
    return Path(str(path or "")).suffix.lower() in IMAGE_EXTS


def free_name(folder: Path, filename: str) -> Path:
    """Destination that overwrites nothing. Subtitles are stored by the name without extension, so neither an audio
    nor an image can have the same name as another item in the folder (videos among themselves can: a.mov and a.mp4)."""
    dest = folder / filename
    stem, suffix = dest.stem, dest.suffix
    clash = dest.exists() or any(p.stem == stem and (is_audio(filename) or is_audio(p.name) or is_image(filename) or is_image(p.name))
                                 for p in folder.iterdir() if p.is_file() and p.suffix != ".part")
    return folder / f"{stem}_{uuid.uuid4().hex[:6]}{suffix}" if clash else dest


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
    """Full ffprobe JSON (format and all tracks), or None if the file cannot be read."""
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
    """Summary with the first video and the first audio; the full record is in shared/tech.py."""
    probe = run_ffprobe(video_file)
    if not probe:
        return None

    fmt = probe.get("format", {})
    streams = probe.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"
                         and not (s.get("disposition") or {}).get("attached_pic")), None)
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
