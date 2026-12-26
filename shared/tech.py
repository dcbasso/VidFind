# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Ficha técnica dos vídeos: contêiner, vídeo, todas as faixas de áudio e legendas embutidas.

O worker chama `scan()` em segundo plano: lê o arquivo original de todo vídeo sem ficha ou cujo arquivo
mudou (upload, pasta de rede, download, corte promovido e o acervo antigo). Não altera arquivos.
Os campos que viram filtro ficam em colunas; o resto sai do JSON do ffprobe (`probe_json`)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from shared.db import get_db, utc_now
from shared.media import run_ffprobe


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fps(stream: dict) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        num, _, den = str(stream.get(key) or "").partition("/")
        n, d = _float(num), _float(den or 1)
        if n and d:
            return round(n / d, 2)
    return None


def _rotation(stream: dict) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            return (_int(side["rotation"]) or 0) % 360
    return (_int((stream.get("tags") or {}).get("rotate")) or 0) % 360


def resolution_class(width: int | None, height: int | None) -> str | None:
    """4k, fhd, hd ou sd, pelo lado maior ou menor (vale para vídeo em pé)."""
    if not width or not height:
        return None
    long, short = max(width, height), min(width, height)
    for name, min_long, min_short in (("4k", 3840, 2160), ("fhd", 1920, 1080), ("hd", 1280, 720)):
        if long >= min_long or short >= min_short:
            return name
    return "sd"


def _track(stream: dict) -> dict:
    tags = stream.get("tags") or {}
    lang = str(tags.get("language") or "").lower()
    return {
        "index": stream.get("index"),
        "codec": stream.get("codec_name"),
        "language": lang if lang and lang != "und" else None,
        "title": tags.get("title") or None,
        "default": bool((stream.get("disposition") or {}).get("default")),
    }


def describe(probe: dict) -> dict:
    """JSON do ffprobe no formato da API (sem o caminho do arquivo)."""
    fmt = probe.get("format") or {}
    streams = probe.get("streams") or []
    stream = next((s for s in streams if s.get("codec_type") == "video"
                   and not (s.get("disposition") or {}).get("attached_pic")), None)
    video = None
    if stream:
        width, height, rotation = stream.get("width"), stream.get("height"), _rotation(stream)
        if rotation in (90, 270):              # celular grava deitado e marca a rotação
            width, height = height, width
        video = {
            "codec": stream.get("codec_name"),
            "profile": stream.get("profile"),
            "level": stream.get("level"),
            "width": width,
            "height": height,
            "rotation": rotation,
            "resolution": resolution_class(width, height),
            "orientation": None if not width or not height else
                           "vertical" if height > width else "horizontal" if width > height else "square",
            "fps": _fps(stream),
            "bit_rate": _int(stream.get("bit_rate")),
            "pix_fmt": stream.get("pix_fmt"),
            "color_space": stream.get("color_space"),
            "color_transfer": stream.get("color_transfer"),
            "color_primaries": stream.get("color_primaries"),
        }
    audio = [{**_track(s), "channels": s.get("channels"), "channel_layout": s.get("channel_layout"),
              "sample_rate": _int(s.get("sample_rate")), "bit_rate": _int(s.get("bit_rate"))}
             for s in streams if s.get("codec_type") == "audio"]
    return {
        "container": {"format": fmt.get("format_name"), "format_name": fmt.get("format_long_name"),
                      "duration": _float(fmt.get("duration")), "bit_rate": _int(fmt.get("bit_rate")),
                      "size": _int(fmt.get("size")), "created": (fmt.get("tags") or {}).get("creation_time"),
                      "timecode": next((t for t in ((s.get("tags") or {}).get("timecode") for s in streams) if t), None)},
        "video": video,
        "audio": audio,
        "subtitles": [_track(s) for s in streams if s.get("codec_type") == "subtitle"],
    }


def _source(raw_path: str, play_path: str) -> tuple[str, int | None, float | None]:
    """Arquivo que a ficha descreve (o original; a versão do player se ele sumiu), com tamanho e data."""
    for path in (raw_path, play_path):
        try:
            st = Path(path).stat()
            return path, st.st_size, st.st_mtime
        except OSError:
            pass
    return raw_path, None, None


def pending(db_path: str | None = None) -> list[tuple[int, str, int | None, float | None]]:
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT v.id, v.raw_path, v.play_path, t.video_id AS has, t.path, t.file_size, t.file_mtime "
            "FROM videos v LEFT JOIN video_tech t ON t.video_id = v.id ORDER BY v.id").fetchall()
    finally:
        conn.close()
    todo = []
    for r in rows:
        source = _source(r["raw_path"], r["play_path"])
        if r["has"] is None or source != (r["path"], r["file_size"], r["file_mtime"]):
            todo.append((r["id"], *source))
    return todo


def save(video_id: int, path: str, size: int | None, mtime: float | None, probe: dict | None,
         error: str | None = None, db_path: str | None = None) -> None:
    info = describe(probe) if probe else {"container": {}, "video": None, "audio": [], "subtitles": []}
    box, video = info["container"], info["video"] or {}
    row = {
        "video_id": video_id, "path": path, "file_size": size, "file_mtime": mtime, "probed_at": utc_now(),
        "error": error, "container": box.get("format"), "duration": box.get("duration"),
        "bit_rate": box.get("bit_rate"), "video_codec": video.get("codec"), "width": video.get("width"),
        "height": video.get("height"), "fps": video.get("fps"), "video_bit_rate": video.get("bit_rate"),
        "pix_fmt": video.get("pix_fmt"), "resolution": video.get("resolution"),
        "orientation": video.get("orientation"), "audio_tracks": None if error else len(info["audio"]),
        "subtitle_tracks": None if error else len(info["subtitles"]),
        "probe_json": json.dumps(probe) if probe else None,
    }
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM video_tech WHERE video_id = ?", (video_id,))
            conn.execute(f"INSERT INTO video_tech ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         list(row.values()))
            conn.execute("DELETE FROM video_audio_tracks WHERE video_id = ?", (video_id,))
            conn.executemany(
                "INSERT INTO video_audio_tracks (video_id, position, codec, channels, channel_layout, sample_rate, "
                "bit_rate, language, title, is_default) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(video_id, n, a["codec"], a["channels"], a["channel_layout"], a["sample_rate"], a["bit_rate"],
                  a["language"], a["title"], int(a["default"])) for n, a in enumerate(info["audio"], 1)])
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def scan(db_path: str | None = None) -> int:
    """Grava a ficha de tudo o que está pendente. Retomável: o que já foi gravado não é relido."""
    done = 0
    for video_id, path, size, mtime in pending(db_path):
        probe = run_ffprobe(Path(path)) if size is not None else None
        error = "missing_file" if size is None else None if probe else "unreadable"
        try:
            save(video_id, path, size, mtime, probe, error, db_path)
        except sqlite3.IntegrityError:      # o vídeo foi apagado durante a leitura
            continue
        if error:
            print(f"⚠️ Ficha técnica: vídeo {video_id} com erro ({error}): {path}", flush=True)
        done += 1
    return done


def get(video_id: int, db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM video_tech WHERE video_id = ?", (video_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return {"status": "pending"}
    if row["error"]:
        return {"status": "error", "error": row["error"], "probed_at": row["probed_at"]}
    return {"status": "ok", "probed_at": row["probed_at"], **describe(json.loads(row["probe_json"]))}


def progress(db_path: str | None = None) -> dict:
    """Para o painel de Tarefas."""
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS total, COUNT(t.video_id) AS done, COUNT(t.error) AS errors "
            "FROM videos v LEFT JOIN video_tech t ON t.video_id = v.id").fetchone()
        return dict(row)
    finally:
        conn.close()
