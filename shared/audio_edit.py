# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Arquivos derivados de áudio: exportar uma faixa em outro formato e trocar ou somar faixa num vídeo.

O original nunca é alterado. Os comandos saem de listas fechadas; nada que a pessoa escreve vira opção."""

from __future__ import annotations

import json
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


TARGETS = (-23, -16, -14)          # LUFS: TV, podcast, streaming
MAX_FADE = 30.0


def adjustments(values, duration: float) -> dict:
    """Valida corte, fade e normalização pedidos. Campo vazio = não mexer."""
    def number(key, low, high):
        raw = values.get(key)
        if raw in (None, ""):
            return None
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise AudioError(f"{key}_invalid") from None
        if not low <= v <= high:                  # NaN também cai aqui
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
    """Duas passadas: mede o trecho e aplica um ganho linear (não comprime a dinâmica quando há folga)."""
    base = f"loudnorm=I={target}:TP=-1.5:LRA=11"
    log = run([*cut, "-i", src, "-map", f"0:a:{track - 1}", "-af", base + ":print_format=json", "-f", "null", "-"])
    found = json.loads(log[log.rindex("{"):log.rindex("}") + 1])
    if found["input_i"] == "-inf":
        raise AudioError("silent", 422)
    return (f"{base}:linear=true:measured_I={found['input_i']}:measured_TP={found['input_tp']}:"
            f"measured_LRA={found['input_lra']}:measured_thresh={found['input_thresh']}:"
            f"offset={found['target_offset']},aresample={rate}")          # o loudnorm sai em 192 kHz


def export(src: str, dst: str, fmt: str, track: int = 1, mono: bool = False, adjust: dict | None = None,
           rate: int = 48000) -> None:
    """Uma faixa em um arquivo só de áudio, com os metadados do original."""
    run(command(src, dst, fmt, track, mono, adjust, rate))


def command(src: str, dst: str, fmt: str, track: int = 1, mono: bool = False, adjust: dict | None = None,
            rate: int = 48000) -> list[str]:
    """Argumentos do ffmpeg para `export`. Com normalização, mede o trecho antes (roda o ffmpeg uma vez)."""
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
    if fmt == "opus":                  # o libopus recusa alguns arranjos, como o 5.1(side)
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
