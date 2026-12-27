# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Conversor: a pessoa escolhe contêiner, codecs, tamanho e faixas. Comum ao web e ao worker.

Tudo vem de listas fechadas; nada do que o usuário manda vira parâmetro livre do ffmpeg.
O original nunca muda: cada conversão gera um arquivo novo em `VIDEOS_PATH/.converted/<id do item>/`."""

from __future__ import annotations

from pathlib import Path

from shared import conversion, tech
from shared.media import run_ffprobe

CONTAINERS = ("mp4", "mkv", "mov", "webm")
# codecs que cada contêiner aceita quando há recodificação ("orig" = copiar sem recodificar, testado à parte)
VIDEO_CODECS = {"mp4": ("h264", "h265", "av1"), "mkv": ("h264", "h265", "av1", "vp9", "prores"),
                "mov": ("h264", "h265", "prores"), "webm": ("vp9", "av1")}
AUDIO_CODECS = {"mp4": ("aac", "mp3", "opus"), "mkv": ("aac", "mp3", "opus", "flac", "pcm"),
                "mov": ("aac", "pcm"), "webm": ("opus",)}
# o que dá para copiar do original para cada contêiner (None = qualquer um)
COPY_VIDEO = {"mp4": ("h264", "hevc", "av1", "mpeg4", "mpeg2video"), "mkv": None,
              "mov": ("h264", "hevc", "prores", "mpeg4", "mpeg2video"), "webm": ("vp8", "vp9", "av1")}
COPY_AUDIO = {"mp4": ("aac", "mp3", "opus", "ac3", "eac3"), "mkv": None,
              "mov": ("aac", "mp3", "ac3", "eac3", "pcm_"), "webm": ("opus", "vorbis")}
RESOLUTIONS = ("orig", "4320", "2160", "1440", "1080", "720", "480", "custom")
FPS = ("orig", "24", "25", "30", "50", "60")
QUALITY = ("high", "balanced", "economy")
BITRATES = ("4", "8", "16", "50")                      # Mbps
AUDIO_KBPS = ("96", "128", "192", "256", "320")
CHANNELS = ("orig", "2", "1")
SAMPLE_RATES = ("orig", "44.1", "48", "96")
LANGS = {"pt": "por", "en": "eng", "es": "spa", "und": "und"}
MAX_TRACKS = 8
MAX_DELAY_MS = 10000
MAX_PER_REQUEST = 10

BASE = {"cont": "mp4", "vcodec": "h264", "res": "orig", "w": 1280, "h": 720, "fps": "orig", "rate": "balanced",
        "acodec": "orig", "abr": "192", "ch": "orig", "sr": "orig"}
PRESETS = {
    "web": {**BASE, "res": "720", "acodec": "aac", "abr": "128"},
    "mobile": {**BASE, "res": "480", "rate": "economy", "acodec": "aac", "abr": "96", "ch": "2"},
    "fhd": {**BASE, "res": "1080", "rate": "high", "acodec": "aac"},
    "archive": {**BASE, "cont": "mkv", "vcodec": "h265", "rate": "high"},
    "edit": {**BASE, "cont": "mov", "vcodec": "prores", "acodec": "pcm"},
}
_CRF = {"h264": {"high": 19, "balanced": 22, "economy": 26}, "h265": {"high": 22, "balanced": 26, "economy": 30},
        "av1": {"high": 28, "balanced": 34, "economy": 40}, "vp9": {"high": 28, "balanced": 33, "economy": 39}}
_ENCODERS = {"aac": "aac", "mp3": "libmp3lame", "opus": "libopus", "flac": "flac", "pcm": "pcm_s24le"}
# estimativa por qualidade: Mbps típicos em 1080p (o resultado real depende muito do conteúdo)
_TYPICAL_MBPS = {"h264": 6.0, "h265": 3.5, "av1": 3.0, "vp9": 4.0, "prores": 147.0}


class ConvertError(ValueError):
    """Entrada inválida; a mensagem é o código de erro da API."""


def source_info(path: str) -> dict:
    """O que o conversor precisa saber do original (o mesmo ffprobe da ficha técnica)."""
    file = Path(path)
    probe = run_ffprobe(file) if file.is_file() else None
    if not probe:
        raise ConvertError("source_unreadable")
    info = tech.describe(probe)
    video = info["video"]
    if not video:
        raise ConvertError("source_without_video")
    return {"ext": file.suffix.lower().lstrip("."), "vcodec": video["codec"], "width": video["width"],
            "height": video["height"], "fps": video["fps"], "duration": info["container"]["duration"] or 0.0,
            "size": file.stat().st_size,
            "tracks": [{"n": n, "codec": a["codec"], "channels": a["channels"], "language": a["language"],
                        "bit_rate": a["bit_rate"]} for n, a in enumerate(info["audio"], 1)]}


def _copies(table: dict, cont: str, codec: str | None) -> bool:
    allowed = table[cont]
    return allowed is None or any(codec == c or (c.endswith("_") and str(codec).startswith(c)) for c in allowed)


def compat(src: dict) -> dict:
    """Para a tela: o que cada contêiner aceita com este original."""
    return {c: {"video": (["orig"] if _copies(COPY_VIDEO, c, src["vcodec"]) else []) + list(VIDEO_CODECS[c]),
                "audio": (["orig"] if all(_copies(COPY_AUDIO, c, t["codec"]) for t in src["tracks"]) else [])
                + list(AUDIO_CODECS[c]) + ["none"]} for c in CONTAINERS}


def copy_containers(codecs: list) -> list[str]:
    """Contêineres que aceitam copiar estes codecs de áudio."""
    return [c for c in CONTAINERS if all(_copies(COPY_AUDIO, c, x) for x in codecs)]


def _pick(raw: dict, key: str, allowed) -> str:
    value = str(raw.get(key, BASE[key]))
    if value not in allowed:
        raise ConvertError(f"{key}_invalid")
    return value


def clean_spec(raw) -> dict:
    """Só a forma (sem olhar o original): é o que um perfil salvo guarda."""
    if not isinstance(raw, dict):
        raise ConvertError("spec_invalid")
    spec = {"cont": _pick(raw, "cont", CONTAINERS),
            "vcodec": _pick(raw, "vcodec", ("orig", "h264", "h265", "av1", "vp9", "prores")),
            "res": _pick(raw, "res", RESOLUTIONS), "fps": _pick(raw, "fps", FPS),
            "rate": _pick(raw, "rate", QUALITY + BITRATES),
            "acodec": _pick(raw, "acodec", ("orig", "none", *_ENCODERS)), "abr": _pick(raw, "abr", AUDIO_KBPS),
            "ch": _pick(raw, "ch", CHANNELS), "sr": _pick(raw, "sr", SAMPLE_RATES)}
    for key, low, high in (("w", 64, 7680), ("h", 64, 4320)):
        try:
            value = int(raw.get(key, BASE[key]))
        except (TypeError, ValueError):
            raise ConvertError("size_invalid") from None
        if spec["res"] == "custom" and not low <= value <= high:
            raise ConvertError("size_invalid")
        spec[key] = max(low, min(high, value)) // 2 * 2
    if spec["vcodec"] != "orig" and spec["vcodec"] not in VIDEO_CODECS[spec["cont"]]:
        raise ConvertError("vcodec_not_in_container")
    if spec["acodec"] not in ("orig", "none") and spec["acodec"] not in AUDIO_CODECS[spec["cont"]]:
        raise ConvertError("acodec_not_in_container")
    if spec["acodec"] == "mp3" and spec["sr"] == "96":
        raise ConvertError("sr_invalid")
    return spec


def original_tracks(src: dict) -> list[dict]:
    langs = {v: k for k, v in LANGS.items()}
    return [{"src": f"o{t['n']}", "lang": langs.get(t["language"], "und"), "delay": 0} for t in src["tracks"]]


def clean_tracks(raw, src: dict, externals: dict[int, dict]) -> list[dict]:
    """`externals`: {id: {"path", "codec"}} dos áudios do acervo que podem virar faixa."""
    if raw is None:
        return original_tracks(src)
    if not isinstance(raw, list) or len(raw) > MAX_TRACKS:
        raise ConvertError("tracks_invalid")
    originals = {f"o{t['n']}" for t in src["tracks"]}
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConvertError("tracks_invalid")
        ref, lang = str(item.get("src", "")), str(item.get("lang", "und"))
        external = ref[1:].isdigit() and ref.startswith("a") and int(ref[1:]) in externals
        if ref not in originals and not external:
            raise ConvertError("track_source_invalid")
        try:
            delay = int(item.get("delay") or 0)
        except (TypeError, ValueError):
            raise ConvertError("delay_invalid") from None
        if lang not in LANGS or abs(delay) > MAX_DELAY_MS:
            raise ConvertError("tracks_invalid")
        out.append({"src": ref, "lang": lang, "delay": delay})
    return out


def validate(raw_spec, raw_tracks, src: dict, externals: dict[int, dict] | None = None) -> tuple[dict, list[dict]]:
    """Perfil + faixas contra este original. Recusa o que o contêiner não aceita e o que não muda nada."""
    externals = externals or {}
    spec = clean_spec(raw_spec)
    tracks = [] if spec["acodec"] == "none" else clean_tracks(raw_tracks, src, externals)
    if spec["vcodec"] == "orig" and not _copies(COPY_VIDEO, spec["cont"], src["vcodec"]):
        raise ConvertError("copy_video_not_in_container")
    if spec["acodec"] == "orig":
        codecs = {f"o{t['n']}": t["codec"] for t in src["tracks"]} | {f"a{i}": e["codec"] for i, e in externals.items()}
        if not all(_copies(COPY_AUDIO, spec["cont"], codecs[t["src"]]) for t in tracks):
            raise ConvertError("copy_audio_not_in_container")
    if spec["acodec"] != "none" and not tracks and (src["tracks"] or raw_tracks is not None):
        raise ConvertError("no_tracks")
    same = (spec["cont"] == src["ext"] and spec["vcodec"] == "orig"
            and (not src["tracks"] if spec["acodec"] == "none" else spec["acodec"] == "orig" and tracks == original_tracks(src)))
    if same:
        raise ConvertError("nothing_changes")
    return spec, tracks


def _size(spec: dict, src: dict) -> tuple[int, int]:
    """Largura e altura do arquivo gerado (aproximadas quando a proporção é mantida)."""
    w, h = src["width"] or 1920, src["height"] or 1080
    if spec["vcodec"] == "orig" or spec["res"] == "orig":
        return w, h
    if spec["res"] == "custom":
        scale = min(spec["w"] / w, spec["h"] / h)
    else:
        scale = int(spec["res"]) / h
    return int(w * scale) // 2 * 2, int(h * scale) // 2 * 2


def upscales(spec: dict, src: dict) -> bool:
    return _size(spec, src)[1] > (src["height"] or 0) > 0


def playable(spec: dict, src: dict) -> bool:
    """Toca nos navegadores atuais? MKV e H.265 não são garantidos."""
    codec = src["vcodec"] if spec["vcodec"] == "orig" else spec["vcodec"]
    return codec in {"mp4": ("h264", "av1"), "mov": ("h264",), "webm": ("vp8", "vp9", "av1"), "mkv": ()}[spec["cont"]]


def estimate(spec: dict, tracks: list[dict], src: dict) -> int:
    """Tamanho aproximado em bytes. Com bitrate fixo erra pouco; por qualidade é só ordem de grandeza."""
    secs = src["duration"]
    source_audio = sum(t["bit_rate"] or 192_000 for t in src["tracks"])
    if spec["vcodec"] == "orig":
        video = max(src["size"] - source_audio * secs / 8, 0)
    else:
        w, h = _size(spec, src)
        if spec["rate"] in BITRATES and spec["vcodec"] != "prores":
            mbps = float(spec["rate"])
        else:
            factor = {"high": 1.6, "economy": 0.6}.get(spec["rate"], 1.0) if spec["vcodec"] != "prores" else 1.0
            mbps = _TYPICAL_MBPS[spec["vcodec"]] * factor * (w * h / 2_073_600) ** 0.8
        video = mbps * 1_000_000 * secs / 8
    rates = {"flac": 700_000, "pcm": 2_300_000}
    if spec["acodec"] == "orig":
        audio = source_audio / max(len(src["tracks"]), 1) * len(tracks)
    else:
        audio = rates.get(spec["acodec"], int(spec["abr"]) * 1000) * len(tracks)
    return int(video + audio * secs / 8)


def _video_args(spec: dict, src: dict, device: str) -> list[str]:
    codec = spec["vcodec"]
    if codec == "orig":
        tag = ["-tag:v", "hvc1"] if src["vcodec"] == "hevc" and spec["cont"] in ("mp4", "mov") else []
        return ["-c:v", "copy", *tag]
    filters = ["bwdif=mode=send_frame:deint=interlaced"]     # só mexe em quadros marcados como entrelaçados
    if spec["res"] == "custom":
        filters.append(f"scale={spec['w']}:{spec['h']}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")
    elif spec["res"] == "orig":
        filters.append("scale='trunc(iw/2)*2':'trunc(ih/2)*2'")
    else:
        filters.append(f"scale=-2:{spec['res']}:flags=lanczos")
    if spec["fps"] != "orig":
        filters.append(f"fps={spec['fps']}")
    out = ["-vf", ",".join(filters)]
    if codec == "prores":
        return out + ["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le"]
    fixed = spec["rate"] in BITRATES
    if codec in ("h264", "h265"):
        eff = {"codec": codec, "speed": "medium", "crf": _CRF[codec]["balanced" if fixed else spec["rate"]]}
        args = conversion.video_args(eff, device)
        if fixed:                                            # troca a qualidade constante pelo bitrate
            for flag in ("-crf", "-cq", "-b:v"):
                if flag in args:
                    i = args.index(flag)
                    del args[i:i + 2]
            args += ["-b:v", f"{spec['rate']}M", "-maxrate", f"{spec['rate']}M", "-bufsize", f"{int(spec['rate']) * 2}M"]
    elif codec == "av1":
        args = ["-c:v", "libsvtav1", "-preset", "8"]
        args += ["-b:v", f"{spec['rate']}M"] if fixed else ["-crf", str(_CRF[codec][spec["rate"]])]
    else:
        args = ["-c:v", "libvpx-vp9", "-row-mt", "1", "-cpu-used", "2"]
        args += ["-b:v", f"{spec['rate']}M"] if fixed else ["-crf", str(_CRF[codec][spec["rate"]]), "-b:v", "0"]
    return out + args + ["-pix_fmt", "yuv420p"]


def build_command(source: str, dst: str, spec: dict, tracks: list[dict], src: dict,
                  externals: dict[int, dict] | None = None, device: str = "cpu") -> list[str]:
    externals = externals or {}
    inputs, maps, per_track = ["-i", source], [], []
    used, external = 1, False
    for i, track in enumerate(tracks):
        ref, delay = track["src"], track["delay"]
        path, stream = (source, int(ref[1:]) - 1) if ref[0] == "o" else (externals[int(ref[1:])]["path"], 0)
        external = external or ref[0] == "a"
        filters = []
        if spec["acodec"] == "orig" and (delay or ref[0] == "a"):   # copiando: o atraso vai na entrada
            inputs += [*(["-itsoffset", f"{delay / 1000:.3f}"] if delay else []), "-i", path]
            maps += ["-map", f"{used}:a:{stream}"]
            used += 1
        elif ref[0] == "a":
            inputs += ["-i", path]
            maps += ["-map", f"{used}:a:{stream}"]
            used += 1
        else:
            maps += ["-map", f"0:a:{stream}"]
        if spec["acodec"] != "orig":
            if delay > 0:
                filters.append(f"adelay={delay}:all=1")
            elif delay < 0:
                filters.append(f"atrim=start={-delay / 1000:.3f},asetpts=PTS-STARTPTS")
            if spec["acodec"] == "opus":      # o libopus recusa alguns arranjos, como o 5.1(side)
                filters.append("aformat=channel_layouts=7.1|5.1|stereo|mono")
        if filters:
            per_track += [f"-filter:a:{i}", ",".join(filters)]
        per_track += [f"-metadata:s:a:{i}", f"language={LANGS[track['lang']]}",
                      f"-disposition:a:{i}", "default" if i == 0 else "0"]
    audio = []
    if not tracks:
        audio = ["-an"]
    elif spec["acodec"] == "orig":
        audio = ["-c:a", "copy"]
    else:
        audio = ["-c:a", _ENCODERS[spec["acodec"]]]
        if spec["acodec"] in ("aac", "mp3", "opus"):
            audio += ["-b:a", f"{spec['abr']}k"]
        if spec["ch"] != "orig":
            audio += ["-ac", spec["ch"]]
        if spec["acodec"] == "opus":
            audio += ["-ar", "48000"]         # o Opus só trabalha em 48 kHz
        elif spec["sr"] != "orig":
            audio += ["-ar", str(int(float(spec["sr"]) * 1000))]
    tail = ["-t", f"{src['duration']:.3f}"] if external and src["duration"] else []      # áudio maior que o vídeo é cortado
    if spec["cont"] in ("mp4", "mov"):
        tail += ["-movflags", "+faststart"]
    return ["ffmpeg", "-y", "-nostdin", *inputs, "-map", "0:V:0", *maps, "-map_metadata", "0",
            *_video_args(spec, src, device), *audio, *per_track, *tail, "-progress", "pipe:1", "-nostats", dst]
