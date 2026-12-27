# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Arquivos derivados de áudio: exportar uma faixa em outro formato e trocar ou somar faixa num vídeo.

O original nunca é alterado. Os comandos saem de listas fechadas; nada que a pessoa escreve vira opção."""

from __future__ import annotations

import subprocess
from pathlib import Path

FORMATS = {                     # formato -> (extensão, opções do ffmpeg)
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


def export(src: str, dst: str, fmt: str, track: int = 1, mono: bool = False) -> None:
    """Uma faixa em um arquivo só de áudio, com os metadados do original."""
    if fmt not in FORMATS:
        raise AudioError("format_invalid")
    cmd = ["-i", src, "-map", f"0:a:{track - 1}", "-map_metadata", "0", *FORMATS[fmt][1]]
    if mono:
        cmd += ["-ac", "1"]
    if fmt in ("wav", "wav24"):
        cmd += ["-write_bext", "1"]
    run(cmd + [dst])


def set_track(video: str, audio: str, dst: str, mode: str, duration: float, existing: int,
              language: str = "") -> None:
    """Novo vídeo com o áudio trocado (`replace`) ou somado (`add`). A imagem é copiada, sem recodificar."""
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
        cmd += ["-t", f"{duration:.3f}"]          # o vídeo manda na duração
    run(cmd + [dst])


def source_of(video: dict) -> str:
    """O original; a versão do player se ele não estiver mais no disco."""
    for path in (video.get("raw_path"), video.get("play_path")):
        if path and Path(path).exists():
            return path
    raise AudioError("missing_file", 404)
