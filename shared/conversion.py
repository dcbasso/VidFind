# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Conversion profiles: validation against closed lists and ffmpeg command. Common to web, downloader and indexer.

The user chooses values, never ffmpeg parameters. The job keeps a copy of the settings (`conversions`),
so editing or deleting the profile does not change what is already queued.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata

CODECS = ("h264", "h265")
HEIGHTS = (0, 2160, 1440, 1080, 720, 480)      # 0 = the original's
SPEEDS = ("fast", "medium", "slow")
FPS = (0, 30, 60)                              # 0 = the original's
AUDIO_KBPS = (96, 128, 192, 256, 320)
CRF_RANGE = (16, 34)
QUALITIES = {"h264": {"high": 19, "balanced": 22, "economy": 26}, "h265": {"high": 22, "balanced": 26, "economy": 30}}
MAX_PROFILES_PER_USER = 30
MAX_PER_VIDEO = 10
# Environment policy for "Automatic" profiles: auto = GPU for H.265 and CPU for H.264 (measured: for H.264 the GPU barely
# gains time and produces larger files); nvidia = GPU whenever possible; cpu = smaller files.
DEVICES = ("auto", "nvidia", "cpu")
PROFILE_DEVICES = ("auto", "cpu", "gpu")
# NVENC: the quality scale (cq) is not equivalent to CRF and the presets have other names.
NVENC = {"h264": "h264_nvenc", "h265": "hevc_nvenc"}
NVENC_CQ_OFFSET = {"h264": 4, "h265": 4}     # measured by SSIM on an RTX 3060 (docs/GPU.md)
NVENC_PRESET = {"fast": "p3", "medium": "p5", "slow": "p7"}
CODEC_LABEL = {"h264": "H.264", "h265": "H.265"}

DEFAULT_SPEC = {"codec": "h264", "height": 720, "quality": "balanced", "crf": None, "speed": "medium", "fps": 0, "audio_kbps": 128, "device": "auto"}
# `token`: keeps the folder and name VidFind has always used (720p/…_720p.mp4). Only system profiles have it.
SYSTEM_PROFILES = {
    "web-720p": ("Web 720p", {**DEFAULT_SPEC, "token": "720p"}),
    "web-1080p": ("Web 1080p", {**DEFAULT_SPEC, "height": 1080, "token": "1080p"}),
    "web-4k": ("Web 4K", {**DEFAULT_SPEC, "height": 2160, "token": "4k"}),
    "h265-1080p": ("H.265 1080p", {**DEFAULT_SPEC, "codec": "h265", "height": 1080}),
}


class ConversionError(ValueError):
    """Invalid input; the message is the API error code."""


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
        out[key] = allowed[allowed.index(v)]    # 720.0 becomes 720
    crf = raw.get("crf")
    if crf is not None and (type(crf) is not int or not CRF_RANGE[0] <= crf <= CRF_RANGE[1]):
        raise ConversionError("crf_invalid")
    out["crf"] = crf
    return out


def snapshot(profiles: list[dict]) -> list[dict]:
    """Copy that goes into the job. H.264 first, from smallest to largest: the video becomes available in the player sooner."""
    items = [{"profile_id": p["id"], "name": p["name"], "spec": p["spec"]} for p in profiles]
    return sorted(items, key=lambda c: (c["spec"]["codec"] != "h264", c["spec"]["height"] or 99999))


def effective(spec: dict, src_height: int | None, src_fps: float | None) -> dict:
    """What will actually be generated: never increases the original's height or FPS. `height` 0 = no resizing."""
    h = min(spec["height"], src_height) if spec["height"] and src_height else spec["height"]
    fps = spec["fps"] if spec["fps"] and (not src_fps or src_fps > spec["fps"] + 0.5) else 0
    crf = spec["crf"] if spec["crf"] is not None else QUALITIES[spec["codec"]][spec["quality"]]
    return {"codec": spec["codec"], "height": h, "crf": crf, "speed": spec["speed"], "fps": fps,
            "audio_kbps": spec["audio_kbps"]}


def resolve_device(pref: str, policy: str, force_cpu: bool, codec: str, gpu_codecs) -> tuple[str, str | None]:
    """Where the conversion actually runs ("cpu" or "nvidia") and, if it is not what the profile asked for, the reason."""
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
    # "auto" stays out of the summary: the names of already generated files do not change
    key = eff if pref == "auto" else {**eff, "device": pref}
    digest = hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()[:6]
    return f"{stem}_{(slug or 'perfil')[:40]}_v{video_id}-{digest}.mp4"


def video_args(eff: dict, device: str = "cpu") -> list[str]:
    """Video encoder (CPU or NVENC), common to conversions and cuts."""
    if device == "nvidia":
        video = ["-c:v", NVENC[eff["codec"]], "-preset", NVENC_PRESET[eff["speed"]], "-rc", "vbr", "-b:v", "0",
                 "-cq", str(eff["crf"] + NVENC_CQ_OFFSET[eff["codec"]])]
    else:
        video = ["-c:v", "libx264" if eff["codec"] == "h264" else "libx265", "-preset", eff["speed"], "-crf", str(eff["crf"])]
        if eff["codec"] == "h265":
            video += ["-x265-params", "log-level=error"]
    if eff["codec"] == "h265":
        video += ["-tag:v", "hvc1"]      # required by Apple
    return video


def build_command(src: str, dst: str, eff: dict, device: str = "cpu") -> list[str]:
    # -2 and trunc: the encoders require even dimensions
    deint = "bwdif=mode=send_frame:deint=interlaced,"      # only frames marked as interlaced (DVD, TV)
    vf = f"scale=-2:'trunc(min({eff['height']},ih)/2)*2'" if eff["height"] else "scale='trunc(iw/2)*2':'trunc(ih/2)*2'"
    if eff["fps"]:
        vf += f",fps={eff['fps']}"
    return ["ffmpeg", "-y", "-nostdin", "-i", src, "-vf", deint + vf, *video_args(eff, device),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{eff['audio_kbps']}k", "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", dst]


def web_safe(path: str, codec: str | None) -> bool:
    """Does the file play in any current browser? `codec` is the ffprobe one (short or long name)."""
    return path.lower().endswith((".mp4", ".mov")) and bool(re.search(r"h\.?264|\bavc", (codec or "").lower()))


def test_nvidia() -> dict:
    """Actually encodes a few frames: just having the card is not enough (driver, library and container must help)."""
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
