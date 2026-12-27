# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Cópia para web: quando o navegador não abre o original (MPEG-2, H.265, MKV, AC-3…), o VidFind gera um
MP4 H.264 ao lado dele, sozinho. O original não muda e a cópia é uma conversão como as outras (aparece em
Arquivos, pode ser apagada). `web_copies` guarda a decisão por item, para não medir de novo nem recriar o que
a pessoa apagou."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared import convert, tech
from shared.db import (create_conversion, create_job, get_db, list_conversions, set_conversion_job, utc_now)
from shared.media import is_audio, is_image, run_ffprobe

PRESET = "webcopy"
NAME = "Cópia para web"
PRIORITY = 1                        # abaixo do que a pessoa pede (5): não atrasa transcrição de arquivo novo
_MP4 = ("mp4", "m4v", "mov")
_AUDIO_OK = ("aac", "mp3", "opus", "vorbis", "flac")


def playable(ext: str, info: dict) -> bool:
    """O `<video>` dos navegadores atuais abre este arquivo, com som? `info` é o de `tech.describe`."""
    video, audio = info.get("video"), info.get("audio") or []
    if not video:
        return True                                     # sem imagem não há o que converter aqui
    if audio and audio[0].get("codec") not in _AUDIO_OK:
        return False                                    # AC-3 num MP4 toca mudo
    if ext in _MP4:
        codec = video.get("codec")
        return codec == "av1" or (codec == "h264" and video.get("pix_fmt") in (None, "yuv420p", "yuvj420p"))
    return ext == "webm" and video.get("codec") in ("vp8", "vp9", "av1")


def _spec(info: dict) -> dict:
    video = info["video"]
    keep = video.get("codec") == "h264" and video.get("pix_fmt") == "yuv420p"      # só trocar a embalagem
    big = not keep and (video.get("height") or 0) > 1080
    return {"kind": "video", "cont": "mp4", "vcodec": "orig" if keep else "h264", "res": "1080" if big else "orig",
            "acodec": "aac", "abr": "192"}


def _current(video_id: int, db_path: str | None) -> int | None:
    """A cópia que já existe ou está a caminho."""
    for row in list_conversions(video_id=video_id, db_path=db_path):
        if row["preset"] == PRESET and (row["output_path"] or row["job_status"] not in (None, "canceled", "failed", "completed")):
            return row["id"]
    return None


def _remember(video_id: int, conversion_id: int | None, db_path: str | None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("INSERT OR REPLACE INTO web_copies (video_id, conversion_id, checked_at) VALUES (?, ?, ?)",
                     (video_id, conversion_id, utc_now()))
    finally:
        conn.close()


def queue(video: dict, user_id: int | None, db_path: str | None = None) -> tuple[int, int | None]:
    """Põe a cópia na fila: (conversão, job). Se já houver uma, devolve ela sem job novo.
    Levanta ConvertError quando o original não pode ser lido."""
    found = _current(video["id"], db_path)
    if found:
        return found, None
    src = convert.source_info(video["raw_path"])
    info = tech.describe(run_ffprobe(Path(video["raw_path"])) or {})
    src["fps_mode"] = tech.frame_timing(video["raw_path"]).get("mode")
    spec, tracks = convert.validate(_spec(info), None, src)
    cid = create_conversion(video["id"], user_id, "", PRESET, spec, tracks, True,
                            convert.estimate(spec, tracks, src), db_path=db_path)
    job = create_job(video_id=video["id"], created_by=user_id, priority=PRIORITY,
                     options={"conversion_ids": [cid], "conversion_names": [NAME]}, db_path=db_path)
    set_conversion_job([cid], job["id"], db_path=db_path)
    _remember(video["id"], cid, db_path)
    return cid, job["id"]


def sweep(db_path: str | None = None, min_age: int = 60) -> int:
    """Confere os itens ainda não vistos e enfileira a cópia dos que o navegador não abre. Roda no worker:
    vale para o que acabou de entrar e para o acervo antigo. Item com job em andamento espera a vez."""
    before = (datetime.now(timezone.utc) - timedelta(seconds=min_age)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_db(db_path)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT v.* FROM videos v WHERE v.play_path = v.raw_path AND v.created_at <= ? "
            "AND NOT EXISTS (SELECT 1 FROM web_copies w WHERE w.video_id = v.id) "
            "AND NOT EXISTS (SELECT 1 FROM derived_items d WHERE d.video_id = v.id) "
            "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.video_id = v.id "
            "                AND j.status NOT IN ('completed', 'failed', 'canceled'))", (before,))]
    finally:
        conn.close()
    made = 0
    for video in rows:
        path = Path(video["raw_path"])
        if is_audio(path.name) or is_image(path.name) or not path.is_file():
            continue
        try:
            probe = run_ffprobe(path)
            if not probe or playable(path.suffix.lower().lstrip("."), tech.describe(probe)):
                _remember(video["id"], None, db_path)
                continue
            queue(video, video.get("created_by"), db_path)
            made += 1
        except Exception as exc:                        # um arquivo estranho não para os outros
            _remember(video["id"], None, db_path)
            print(f"⚠️ Cópia para web de {path.name}: {exc}", file=sys.stderr, flush=True)
    return made
