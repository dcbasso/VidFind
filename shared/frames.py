# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Um quadro do vídeo como arquivo de imagem, do jeito que ele aparece na tela."""

from __future__ import annotations

import os
import subprocess

FORMATS = {"png": [], "jpg": ["-q:v", "2"]}
TIMEOUT = 600
# desentrelaça só o que é entrelaçado e corrige pixel não quadrado (DVD)
FILTERS = "yadif=deint=interlaced,scale='trunc(iw*sar/2)*2':ih,setsar=1"


class FrameError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def grab(src: str, dst: str, seconds: float, fmt: str) -> None:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{seconds:.3f}", "-i", src, "-map", "0:v:0",
           "-frames:v", "1", "-vf", FILTERS, *FORMATS[fmt], dst]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=TIMEOUT)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        raise FrameError("frame_failed", 422) from None
    if not os.path.isfile(dst) or not os.path.getsize(dst):     # instante depois do fim: nada sai
        raise FrameError("time_invalid")
