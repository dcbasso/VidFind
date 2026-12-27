# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Audio quality: loudness (EBU R128), true peak, silences, distortion, silent channel, phase and waveform.

The worker calls `scan()` in the background for each audio track the technical data listed. It only reads the
original file; everything comes out of ffmpeg."""

from __future__ import annotations

import array
import json
import math
import re
import sqlite3
import subprocess
import sys

from shared.db import get_db, utc_now

MAX_TRACKS = 8
POINTS = 600                    # waveform bars
SILENCE_DB, SILENCE_MIN = -50, 2.0
LONG_SILENCE = 5.0
FLOOR = -70.0                   # below this it is silence
ISSUES = ("silent", "clipping", "true_peak", "long_silence", "dead_channel", "phase", "low_volume", "loud")
TIMEOUT = 3600


def _num(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return None if math.isnan(value) else max(value, -120.0)      # -inf becomes a floor that fits in JSON


def _run(path: str, track: int, filters: str) -> str:
    cmd = ["ffmpeg", "-nostdin", "-nostats", "-hide_banner", "-threads", "2", "-i", path,
           "-map", f"0:a:{track - 1}", "-af", filters, "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg")
    return proc.stderr


def parse(log: str) -> dict:
    """Output of `astats,silencedetect,ebur128` as numbers."""
    channels = []
    for block in re.split(r"\] (?=Channel: \d+|Overall)", log)[1:]:
        if not block.startswith("Channel:"):
            continue
        found = {}
        for key, label in (("peak", "Peak level dB"), ("rms", "RMS level dB"), ("flat", "Flat factor")):
            m = re.search(rf"{label}: (\S+)", block)
            found[key] = _num(m.group(1)) if m else None
        channels.append(found)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
    silences = [{"start": round(max(0.0, a), 2), "end": round(b, 2)} for a, b in zip(starts, ends)]
    summary = log.rsplit("Summary:", 1)[1] if "Summary:" in log else ""

    def pick(pattern):
        m = re.search(pattern, summary)
        return _num(m.group(1)) if m else None

    return {"lufs": pick(r"I:\s+(\S+) LUFS"), "lra": pick(r"LRA:\s+(\S+) LU\b"),
            "true_peak": pick(r"True peak:\s+Peak:\s+(\S+) dBFS"), "channels": channels, "silences": silences}


def issues_of(data: dict) -> list[str]:
    channels = data.get("channels") or []
    peaks = [c["peak"] for c in channels if c.get("peak") is not None]
    rms = [c["rms"] for c in channels if c.get("rms") is not None]
    lufs, tp = data.get("lufs"), data.get("true_peak")
    if not rms or max(rms) <= FLOOR:
        return ["silent"]
    out = []
    # at full scale with repeated samples (or above it): the signal was clipped
    if any(c.get("peak") is not None and (c["peak"] > 0.01 or (c["peak"] >= -0.1 and (c.get("flat") or 0) > 0))
           for c in channels):
        out.append("clipping")
    elif (tp is not None and tp > -1.0) or (peaks and max(peaks) > -0.1):
        out.append("true_peak")
    if any(s["end"] - s["start"] >= LONG_SILENCE for s in data.get("silences") or []):
        out.append("long_silence")
    if len(rms) > 1 and min(rms) <= FLOOR:
        out.append("dead_channel")
    mid = data.get("mid_rms")
    if mid is not None and len(rms) == 2 and min(rms) > FLOOR and mid < max(rms) - 15:
        out.append("phase")          # when the channels are summed, the sound almost disappears
    if lufs is not None and lufs < -30:
        out.append("low_volume")
    if lufs is not None and lufs > -9:
        out.append("loud")
    return out


def waveform(path: str, track: int, points: int = POINTS) -> list[int]:
    """Peak of each excerpt, from 0 to 100. Decodes at 8 kHz mono, reading gradually."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", path, "-map", f"0:a:{track - 1}",
           "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    blocks: list[int] = []
    try:
        assert proc.stdout is not None
        while chunk := proc.stdout.read(1600):       # 0.1 s
            samples = array.array("h", chunk[: len(chunk) // 2 * 2])
            if sys.byteorder == "big":
                samples.byteswap()
            if samples:
                blocks.append(max(max(samples), -min(samples)))
        if proc.wait(timeout=TIMEOUT) != 0:
            raise RuntimeError("ffmpeg")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    n = min(points, len(blocks))
    return [round(min(32767, max(blocks[i * len(blocks) // n:(i + 1) * len(blocks) // n])) / 32767 * 100)
            for i in range(n)]


def analyze(path: str, track: int = 1) -> dict:
    data = parse(_run(path, track, f"astats=measure_perchannel=Peak_level+RMS_level+Flat_factor:measure_overall=none,"
                                   f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_MIN},ebur128=peak=true:framelog=quiet"))
    if len(data["channels"]) == 2:
        mid = parse(_run(path, track, "pan=mono|c0=0.5*c0+0.5*c1,"
                                      "astats=measure_perchannel=RMS_level:measure_overall=none"))["channels"]
        data["mid_rms"] = mid[0]["rms"] if mid else None
    data["silence_total"] = round(sum(s["end"] - s["start"] for s in data["silences"]), 1)
    data["peaks"] = waveform(path, track)
    return data


def pending(db_path: str | None = None) -> list[tuple[int, int, str, int, float]]:
    """(video, track, file, size, date) without analysis or with the file replaced since the analysis."""
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT t.video_id, a.position, t.path, t.file_size, t.file_mtime FROM video_tech t "
            "JOIN video_audio_tracks a ON a.video_id = t.video_id AND a.position <= ? "
            "LEFT JOIN audio_quality q ON q.video_id = a.video_id AND q.position = a.position "
            "AND q.path = t.path AND q.file_size IS t.file_size AND q.file_mtime IS t.file_mtime "
            "WHERE t.error IS NULL AND q.video_id IS NULL ORDER BY t.video_id, a.position",
            (MAX_TRACKS,)).fetchall()
    finally:
        conn.close()
    return [tuple(r) for r in rows]


def save(video_id: int, position: int, path: str, size, mtime, data: dict | None, db_path: str | None = None) -> None:
    data = dict(data or {})
    peaks = data.pop("peaks", [])
    issues = issues_of(data) if data else []
    conn = get_db(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO audio_quality (video_id, position, path, file_size, file_mtime, analyzed_at, "
            "error, lufs, data_json, issues_json, peaks_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (video_id, position, path, size, mtime, utc_now(), None if data else "unreadable", data.get("lufs"),
             json.dumps(data), json.dumps(issues), json.dumps(peaks)))
    finally:
        conn.close()


def scan(db_path: str | None = None, limit: int | None = None) -> int:
    done = 0
    for video_id, position, path, size, mtime in pending(db_path)[:limit]:
        try:
            data = analyze(path, position)
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            data = None
            print(f"⚠️ Audio quality: could not analyze video {video_id}, track {position}", flush=True)
        try:
            save(video_id, position, path, size, mtime, data, db_path)
        except sqlite3.IntegrityError:      # deleted during the analysis
            continue
        done += 1
    return done


def get(video_id: int, db_path: str | None = None) -> dict:
    """For the screen: `pending` (not analyzed yet), `none` (no audio) or `ok` with one entry per track."""
    conn = get_db(db_path)
    try:
        tech = conn.execute("SELECT error, audio_tracks FROM video_tech WHERE video_id = ?", (video_id,)).fetchone()
        rows = conn.execute("SELECT * FROM audio_quality WHERE video_id = ? ORDER BY position", (video_id,)).fetchall()
    finally:
        conn.close()
    if tech and not tech["error"] and not tech["audio_tracks"]:
        return {"status": "none", "tracks": []}
    tracks = [{"position": r["position"], "error": r["error"], "analyzed_at": r["analyzed_at"],
               "issues": json.loads(r["issues_json"]), "peaks": json.loads(r["peaks_json"]),
               **json.loads(r["data_json"])} for r in rows]
    return {"status": "ok" if tracks else "pending", "tracks": tracks}


def by_video(db_path: str | None = None) -> dict[int, dict]:
    """Summary for the Library: the problems of all tracks and the loudness of the first."""
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT video_id, position, lufs, issues_json FROM audio_quality "
                            "WHERE error IS NULL ORDER BY video_id, position").fetchall()
    finally:
        conn.close()
    out: dict[int, dict] = {}
    for r in rows:
        item = out.setdefault(r["video_id"], {"lufs": r["lufs"], "issues": []})
        item["issues"] += [i for i in json.loads(r["issues_json"]) if i not in item["issues"]]
    return out
