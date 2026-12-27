# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Miniaturas: uma automática (quadro do vídeo) e, se a pessoa quiser, uma própria por cima.

Ficam ao lado do banco (volume `db_data`), por id do vídeo; o original não é tocado.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from pathlib import Path

from shared import db
from shared.media import is_image

WIDTH = 480
MAX_UPLOAD = 8 * 1024 * 1024
# o demuxer é escolhido pelos primeiros bytes: nunca deixar o ffmpeg adivinhar o formato de um arquivo enviado
_FORMATS = ((b"\xff\xd8\xff", "jpeg_pipe"), (b"\x89PNG\r\n\x1a\n", "png_pipe"), (b"RIFF", "webp_pipe"))
_slots = threading.Semaphore(2)      # uma grade pede dezenas de miniaturas de uma vez


class ThumbError(ValueError):
    """Código de erro da API."""


def folder() -> Path:
    return Path(os.environ.get("THUMBS_PATH") or Path(os.environ.get("DB_PATH") or db.DB_PATH_DEFAULT).parent / "thumbs")


def auto_path(video_id: int) -> Path:
    return folder() / f"{int(video_id)}.jpg"


def custom_path(video_id: int) -> Path:
    return folder() / f"{int(video_id)}.custom.jpg"


def _render(input_args: list[str], dst: Path, pick: bool) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = f"scale=w=trunc(iw*sar/2)*2:h=ih,scale={WIDTH}:-2,setsar=1"
    if pick:
        vf = "thumbnail=50," + vf       # o quadro mais representativo do trecho, não um preto de transição
    fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=dst.parent)
    os.close(fd)
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", *input_args, "-frames:v", "1", "-vf", vf,
                            "-q:v", "4", tmp], capture_output=True, timeout=60)
        if r.returncode or not os.path.getsize(tmp):
            return False
        os.replace(tmp, dst)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        Path(tmp).unlink(missing_ok=True)


def _source(video: dict) -> str | None:
    return next((p for p in (video.get("play_path"), video.get("raw_path")) if p and os.path.isfile(p)), None)


def get(video: dict) -> Path | None:
    """A própria, se houver; senão a automática, gerada na primeira vez que alguém pede."""
    own, auto = custom_path(video["id"]), auto_path(video["id"])
    if own.is_file():
        return own
    if auto.is_file():
        return auto
    src = _source(video)
    if not src:
        return None
    at = f"{max(0.0, float(video.get('duration') or 0) * 0.15):.2f}"
    with _slots:
        if is_image(src):
            from shared import images
            return auto if auto.is_file() or images.thumbnail(src, auto, WIDTH) else None
        if auto.is_file() or _render(["-ss", at, "-i", src], auto, pick=True):
            return auto
    return None


def from_frame(video: dict, seconds: float) -> None:
    """Usa o quadro que a pessoa escolheu no player."""
    src = _source(video)
    if not src or not 0 <= seconds <= float(video.get("duration") or 0) + 1:
        raise ThumbError("time_invalid")
    if not _render(["-ss", f"{seconds:.2f}", "-i", src], custom_path(video["id"]), pick=False):
        raise ThumbError("frame_failed")


def from_image(video_id: int, data: bytes) -> None:
    fmt = next((f for magic, f in _FORMATS if data.startswith(magic) and (f != "webp_pipe" or data[8:12] == b"WEBP")), None)
    if not fmt or len(data) > MAX_UPLOAD:
        raise ThumbError("image_invalid")
    with tempfile.NamedTemporaryFile() as src:
        src.write(data)
        src.flush()
        if not _render(["-f", fmt, "-i", src.name], custom_path(video_id), pick=False):
            raise ThumbError("image_invalid")


def reset(video_id: int) -> None:
    custom_path(video_id).unlink(missing_ok=True)


def remove(video_id: int) -> None:
    """Vídeo apagado: vão as duas."""
    for p in (custom_path(video_id), auto_path(video_id)):
        p.unlink(missing_ok=True)
