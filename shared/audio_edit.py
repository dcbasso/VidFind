# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Files derived from audio: export a track in another format and swap or add a track in a video.

The original is never changed. The commands come from closed lists; nothing the person writes becomes an option."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

FORMATS = {                     # format -> (extension, ffmpeg options)
    "wav": (".wav", ["-c:a", "pcm_s16le"]),
    "wav24": (".wav", ["-c:a", "pcm_s24le"]),
    "flac": (".flac", ["-c:a", "flac"]),
    "mp3": (".mp3", ["-c:a", "libmp3lame", "-b:a", "192k"]),
    "m4a": (".m4a", ["-c:a", "aac", "-b:a", "192k"]),
    "opus": (".opus", ["-c:a", "libopus", "-b:a", "128k"]),
}
TIMEOUT = 900


class AudioError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def run(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(["ffmpeg", "-nostdin", "-nostats", "-hide_banner", "-y", *cmd], capture_output=True,
                              text=True, errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise AudioError("too_long", 422) from exc
    if proc.returncode != 0:
        raise AudioError("convert_failed", 422)
    return proc.stderr


TARGETS = (-23, -16, -14)          # LUFS: TV, podcast, streaming
MAX_FADE = 30.0


def adjustments(values, duration: float) -> dict:
    """Validates the requested cut, fade and normalization. Empty field = leave as is."""
    def number(key, low, high):
        raw = values.get(key)
        if raw in (None, ""):
            return None
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise AudioError(f"{key}_invalid") from None
        if not low <= v <= high:                  # NaN also lands here
            raise AudioError(f"{key}_invalid")
        return v

    limit = duration or 24 * 3600
    start, end = number("start", 0, limit) or 0.0, number("end", 0, limit + 1)
    end = min(end, limit) if end is not None else None
    if end is not None and end - start < 0.1:
        raise AudioError("end_invalid")
    target = number("normalize", -23, -14)
    if target is not None and target not in TARGETS:
        raise AudioError("normalize_invalid")
    fade_in, fade_out = number("fade_in", 0, MAX_FADE) or 0.0, number("fade_out", 0, MAX_FADE) or 0.0
    length = ((end if end is not None else duration) - start) if (end is not None or duration) else None
    if length is not None and (length <= 0 or fade_in + fade_out > length):
        raise AudioError("fade_out_invalid" if length > 0 else "start_invalid")
    return {"start": start, "end": end, "fade_in": fade_in, "fade_out": fade_out, "normalize": target,
            "length": length}


def _loudnorm(cut: list[str], src: str, track: int, target: float, rate: int) -> str:
    """Two passes: measures the excerpt and applies a linear gain (does not compress the dynamics when there is headroom)."""
    base = f"loudnorm=I={target}:TP=-1.5:LRA=11"
    log = run([*cut, "-i", src, "-map", f"0:a:{track - 1}", "-af", base + ":print_format=json", "-f", "null", "-"])
    found = json.loads(log[log.rindex("{"):log.rindex("}") + 1])
    if found["input_i"] == "-inf":
        raise AudioError("silent", 422)
    return (f"{base}:linear=true:measured_I={found['input_i']}:measured_TP={found['input_tp']}:"
            f"measured_LRA={found['input_lra']}:measured_thresh={found['input_thresh']}:"
            f"offset={found['target_offset']},aresample={rate}")          # loudnorm outputs at 192 kHz


def export(src: str, dst: str, fmt: str, track: int = 1, mono: bool = False, adjust: dict | None = None,
           rate: int = 48000) -> None:
    """One track into an audio-only file, with the original's metadata."""
    run(command(src, dst, fmt, track, mono, adjust, rate))


def command(src: str, dst: str, fmt: str, track: int = 1, mono: bool = False, adjust: dict | None = None,
            rate: int = 48000) -> list[str]:
    """ffmpeg arguments for `export`. With normalization, measures the excerpt first (runs ffmpeg once)."""
    if fmt not in FORMATS:
        raise AudioError("format_invalid")
    a = adjust or {}
    cut = []
    if a.get("start"):
        cut += ["-ss", f"{a['start']:.3f}"]
    if a.get("end") is not None:
        cut += ["-to", f"{a['end']:.3f}"]
    filters = []
    if a.get("normalize") is not None:
        filters.append(_loudnorm(cut, src, track, a["normalize"], rate if fmt != "opus" else 48000))
    if a.get("fade_in"):
        filters.append(f"afade=t=in:d={a['fade_in']}")
    if a.get("fade_out") and a.get("length"):
        filters.append(f"afade=t=out:st={a['length'] - a['fade_out']:.3f}:d={a['fade_out']}")
    cmd = [*cut, "-i", src, "-map", f"0:a:{track - 1}", "-map_metadata", "0", *FORMATS[fmt][1]]
    if fmt == "opus":                  # libopus refuses some layouts, such as 5.1(side)
        filters.append("aformat=channel_layouts=7.1|5.1|stereo|mono")
    if filters:
        cmd += ["-af", ",".join(filters)]
    if mono:
        cmd += ["-ac", "1"]
    if fmt in ("wav", "wav24"):
        cmd += ["-write_bext", "1"]
    return cmd + [dst]


def set_track(video: str, audio: str, dst: str, mode: str, duration: float, existing: int,
              language: str = "") -> None:
    """New video with the audio replaced (`replace`) or added (`add`). The picture is copied, without re-encoding."""
    if mode not in ("replace", "add"):
        raise AudioError("mode_invalid")
    keep = existing if mode == "add" else 0
    cmd = ["-i", video, "-i", audio, "-map", "0:v:0"]
    if keep:
        cmd += ["-map", "0:a"]
    cmd += ["-map", "1:a:0", "-map_metadata", "0", "-c:v", "copy", "-c:a", "copy",
            f"-c:a:{keep}", "aac", f"-b:a:{keep}", "192k"]
    if language:
        cmd += [f"-metadata:s:a:{keep}", f"language={language}"]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]          # the video dictates the duration
    run(cmd + [dst])


def source_of(video: dict) -> str:
    """The original; the player version if it is no longer on disk."""
    for path in (video.get("raw_path"), video.get("play_path")):
        if path and Path(path).exists():
            return path
    raise AudioError("missing_file", 404)
