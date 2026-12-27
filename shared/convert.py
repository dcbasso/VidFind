# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Converter: the person chooses container, codecs, size and tracks. Common to web and the worker.

Everything comes from closed lists; nothing the user sends becomes a free ffmpeg parameter.
The original never changes: each conversion generates a new file in `VIDEOS_PATH/.converted/<item id>/`."""

from __future__ import annotations

import glob
import re
from pathlib import Path

from shared import audio_edit, conversion, tech
from shared.media import run_ffprobe

CONTAINERS = ("mp4", "mkv", "mov", "webm")
# codecs each container accepts when re-encoding ("orig" = copy without re-encoding, tested separately)
VIDEO_CODECS = {"mp4": ("h264", "h265", "av1"), "mkv": ("h264", "h265", "av1", "vp9", "prores"),
                "mov": ("h264", "h265", "prores"), "webm": ("vp9", "av1")}
AUDIO_CODECS = {"mp4": ("aac", "mp3", "opus"), "mkv": ("aac", "mp3", "opus", "flac", "pcm"),
                "mov": ("aac", "pcm"), "webm": ("opus",)}
# what can be copied from the original into each container (None = any)
COPY_VIDEO = {"mp4": ("h264", "hevc", "av1", "mpeg4", "mpeg2video"), "mkv": None,
              "mov": ("h264", "hevc", "prores", "mpeg4", "mpeg2video"), "webm": ("vp8", "vp9", "av1")}
COPY_AUDIO = {"mp4": ("aac", "mp3", "opus", "ac3", "eac3"), "mkv": None,
              "mov": ("aac", "mp3", "ac3", "eac3", "pcm_"), "webm": ("opus", "vorbis")}
RESOLUTIONS = ("orig", "4320", "2160", "1440", "1080", "720", "480", "custom")
FPS = ("orig", "cfr", "24", "25", "30", "50", "60")
QUALITY = ("high", "balanced", "economy")
BITRATES = ("4", "8", "16", "50")                      # Mbps
AUDIO_KBPS = ("96", "128", "192", "256", "320")
CHANNELS = ("orig", "2", "1")
SAMPLE_RATES = ("orig", "44.1", "48", "96")
LANGS = {"pt": "por", "en": "eng", "es": "spa", "und": "und"}
MAX_TRACKS = 8
MAX_DELAY_MS = 10000
MAX_PER_REQUEST = 10
MAX_BATCH = 50                                          # files in a batch
SUBS = ("none", "embed", "burn")                        # no subtitles, toggleable in the player, burned into the picture
SUB_SIZES = {"small": 12, "medium": 16, "large": 22}    # libass scales by height (base 288)
SUB_COLORS = {"white": "&H00FFFFFF", "yellow": "&H0000FFFF"}
SUB_BACKGROUNDS = ("outline", "box")
SUB_POSITIONS = {"bottom": 2, "top": 6}                 # alignment in the old SSA standard (6 = top, center)
_SUB_SRC = re.compile(r"all|orig|auto|t:(main|[a-z]{2}(-[A-Z]{2})?)|o[0-9]{1,2}")
_TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")
_SUB_CODEC = {"mp4": "mov_text", "mov": "mov_text", "mkv": "srt", "webm": "webvtt"}

KINDS = ("video", "audio", "image")
AUDIO_FORMATS = tuple(audio_edit.FORMATS)              # wav, wav24, flac, mp3, m4a, opus
_LOSSLESS = ("wav", "wav24", "flac")
_LOSSLESS_CODEC = {"wav": "pcm_s16le", "wav24": "pcm_s24le", "flac": "flac"}
NORMALIZE = ("", "-23", "-16", "-14")
IMAGE_FORMATS = ("jpg", "png", "webp", "tiff", "avif")
IMAGE_SIZES = ("orig", "3840", "2560", "1920", "1280", "640", "custom")     # longer side; never upscales
IMAGE_QUALITY = ("high", "balanced", "economy")
IMAGE_META = ("keep", "nogps", "none")
AUDIO_BASE = {"kind": "audio", "fmt": "mp3", "abr": "192", "ch": "orig", "sr": "orig", "track": 1,
              "start": None, "end": None, "fade_in": 0, "fade_out": 0, "normalize": ""}
IMAGE_BASE = {"kind": "image", "fmt": "jpg", "res": "orig", "w": 1920, "h": 1080, "quality": "balanced",
              "meta": "keep", "bg": "white"}

BASE = {"kind": "video", "cont": "mp4", "vcodec": "h264", "res": "orig", "w": 1280, "h": 720, "fps": "orig", "rate": "balanced",
        "acodec": "orig", "abr": "192", "ch": "orig", "sr": "orig",
        "subs": "none", "sub_src": "all", "sub_size": "medium", "sub_color": "white", "sub_bg": "outline",
        "sub_pos": "bottom"}
PRESETS = {
    "web": {**BASE, "res": "720", "acodec": "aac", "abr": "128"},
    "mobile": {**BASE, "res": "480", "rate": "economy", "acodec": "aac", "abr": "96", "ch": "2"},
    "fhd": {**BASE, "res": "1080", "rate": "high", "acodec": "aac"},
    "archive": {**BASE, "cont": "mkv", "vcodec": "h265", "rate": "high"},
    "edit": {**BASE, "cont": "mov", "vcodec": "prores", "acodec": "pcm"},
    "a_mp3": AUDIO_BASE,
    "a_podcast": {**AUDIO_BASE, "abr": "128", "ch": "1", "normalize": "-16"},
    "a_aac": {**AUDIO_BASE, "fmt": "m4a"},
    "a_flac": {**AUDIO_BASE, "fmt": "flac"},
    "a_tv": {**AUDIO_BASE, "fmt": "wav24", "sr": "48", "normalize": "-23"},
    "i_web": {**IMAGE_BASE, "fmt": "webp", "res": "1920", "meta": "nogps"},
    "i_share": {**IMAGE_BASE, "res": "1280", "quality": "economy", "meta": "none"},
    "i_jpg": {**IMAGE_BASE, "quality": "high"},
    "i_master": {**IMAGE_BASE, "fmt": "tiff"},
}
_CRF = {"h264": {"high": 19, "balanced": 22, "economy": 26}, "h265": {"high": 22, "balanced": 26, "economy": 30},
        "av1": {"high": 28, "balanced": 34, "economy": 40}, "vp9": {"high": 28, "balanced": 33, "economy": 39}}
_ENCODERS = {"aac": "aac", "mp3": "libmp3lame", "opus": "libopus", "flac": "flac", "pcm": "pcm_s24le"}
# estimate by quality: typical Mbps at 1080p (the real result depends a lot on the content)
_TYPICAL_MBPS = {"h264": 6.0, "h265": 3.5, "av1": 3.0, "vp9": 4.0, "prores": 147.0}


class ConvertError(ValueError):
    """Invalid input; the message is the API error code."""


def source_info(path: str) -> dict:
    """What the converter needs to know about the original (the same ffprobe as the technical data)."""
    file = Path(path)
    probe = run_ffprobe(file) if file.is_file() else None
    if not probe:
        raise ConvertError("source_unreadable")
    info = tech.describe(probe)
    video = info["video"]
    if not video:
        raise ConvertError("source_without_video")
    return {"kind": "video", "ext": file.suffix.lower().lstrip("."), "vcodec": video["codec"], "width": video["width"],
            "rate": video["rate"], "fps_mode": None,          # the caller puts in what the technical data measured
            "height": video["height"], "fps": video["fps"], "duration": info["container"]["duration"] or 0.0,
            "size": file.stat().st_size, "tracks": _tracks_of(info),
            "subs": [{"n": n, "codec": s["codec"], "language": s["language"], "text": s["codec"] in _TEXT_SUBS}
                     for n, s in enumerate(info["subtitles"], 1)],
            "transcripts": {}}


def transcripts(videos_path: str, srt_path: str, video: dict) -> dict[str, str]:
    """{language: .srt file} that VidFind generated for the item. `main` is the primary language (file with no suffix)."""
    for candidate in (video.get("play_path"), video["raw_path"]):
        if not candidate:
            continue
        path, base = Path(candidate).resolve(), Path(videos_path).resolve()
        rel = path.relative_to(base) if base in path.parents else Path(path.name)
        folder, stem, found = Path(srt_path) / rel.parent, rel.stem, {}
        for file in sorted(folder.glob(glob.escape(stem) + "*.srt")):
            match = re.fullmatch(re.escape(stem) + r"(?:\.([a-z]{2}(?:-[A-Z]{2})?))?\.srt", file.name)
            if match and file.stat().st_size:
                found[match.group(1) or "main"] = str(file)
        if found:
            return found
    return {}


def _tracks_of(info: dict) -> list[dict]:
    return [{"n": n, "codec": a["codec"], "channels": a["channels"], "language": a["language"],
             "bit_rate": a["bit_rate"], "sample_rate": a.get("sample_rate")} for n, a in enumerate(info["audio"], 1)]


def audio_source_info(path: str) -> dict:
    file = Path(path)
    probe = run_ffprobe(file) if file.is_file() else None
    if not probe:
        raise ConvertError("source_unreadable")
    info = tech.describe(probe)
    if not info["audio"]:
        raise ConvertError("source_without_audio")
    return {"kind": "audio", "ext": file.suffix.lower().lstrip("."), "duration": info["container"]["duration"] or 0.0,
            "size": file.stat().st_size, "tracks": _tracks_of(info)}


def kind_of(spec) -> str:
    """Profiles saved before audio and images have no `kind`: they are video ones."""
    return str(spec.get("kind") or "video") if isinstance(spec, dict) else "video"


def output_info(path: str) -> dict:
    """What actually came out, to show on screen: display size and frame rate."""
    video = (tech.describe(run_ffprobe(Path(path)) or {})["video"]) or {}
    if not video:
        return {}
    timing = tech.frame_timing(path)
    return {"width": video["width"], "height": video["height"], "display_width": video["display_width"],
            "fps": video["fps"], "fps_mode": timing.get("mode"), "fps_min": timing.get("fps_min"),
            "fps_max": timing.get("fps_max"), "fps_irregular": timing.get("irregular")}


def output_path(videos_path: str, video_id: int, source: str, cid: int, ext: str) -> Path:
    """Hidden folder: the scanner does not reindex what the converter generates."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(source).stem).strip("_")[:60] or "video"
    return Path(videos_path) / ".converted" / str(video_id) / f"{slug}_{cid}.{ext}"


def extension(spec: dict) -> str:
    kind = kind_of(spec)
    if kind == "audio":
        return audio_edit.FORMATS[spec["fmt"]][0].lstrip(".")
    return spec["fmt"] if kind == "image" else spec["cont"]


def _copies(table: dict, cont: str, codec: str | None) -> bool:
    allowed = table[cont]
    return allowed is None or any(codec == c or (c.endswith("_") and str(codec).startswith(c)) for c in allowed)


def compat(src: dict) -> dict:
    """For the screen: what each container accepts with this original."""
    return {c: {"video": (["orig"] if _copies(COPY_VIDEO, c, src["vcodec"]) else []) + list(VIDEO_CODECS[c]),
                "audio": (["orig"] if all(_copies(COPY_AUDIO, c, t["codec"]) for t in src["tracks"]) else [])
                + list(AUDIO_CODECS[c]) + ["none"]} for c in CONTAINERS}


def copy_containers(codecs: list) -> list[str]:
    """Containers that accept copying these audio codecs."""
    return [c for c in CONTAINERS if all(_copies(COPY_AUDIO, c, x) for x in codecs)]


def _pick(raw: dict, key: str, allowed, base: dict = BASE) -> str:
    value = str(raw.get(key, base[key]))
    if value not in allowed:
        raise ConvertError(f"{key}_invalid")
    return value


def clean_spec(raw) -> dict:
    """Only the shape (without looking at the original): it is what a saved profile stores."""
    if not isinstance(raw, dict):
        raise ConvertError("spec_invalid")
    kind = kind_of(raw)
    if kind not in KINDS:
        raise ConvertError("kind_invalid")
    if kind == "audio":
        return _clean_audio(raw)
    if kind == "image":
        return _clean_image(raw)
    spec = {"kind": "video", "cont": _pick(raw, "cont", CONTAINERS),
            "vcodec": _pick(raw, "vcodec", ("orig", "h264", "h265", "av1", "vp9", "prores")),
            "res": _pick(raw, "res", RESOLUTIONS), "fps": _pick(raw, "fps", FPS),
            "rate": _pick(raw, "rate", QUALITY + BITRATES),
            "acodec": _pick(raw, "acodec", ("orig", "none", *_ENCODERS)), "abr": _pick(raw, "abr", AUDIO_KBPS),
            "ch": _pick(raw, "ch", CHANNELS), "sr": _pick(raw, "sr", SAMPLE_RATES),
            "subs": _pick(raw, "subs", SUBS), "sub_size": _pick(raw, "sub_size", tuple(SUB_SIZES)),
            "sub_color": _pick(raw, "sub_color", tuple(SUB_COLORS)), "sub_bg": _pick(raw, "sub_bg", SUB_BACKGROUNDS),
            "sub_pos": _pick(raw, "sub_pos", tuple(SUB_POSITIONS)), "sub_src": str(raw.get("sub_src") or "all")}
    if spec["vcodec"] == "orig":
        spec["fps"] = "orig"                                    # when copying, the frames do not change
    if not _SUB_SRC.fullmatch(spec["sub_src"]):
        raise ConvertError("sub_src_invalid")
    if spec["subs"] == "burn" and spec["sub_src"] == "all":
        spec["sub_src"] = "auto"                                # only one can be burned in
    elif spec["subs"] == "embed" and spec["sub_src"] == "auto":
        spec["sub_src"] = "all"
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


def _number(raw: dict, key: str) -> float | None:
    value = raw.get(key)
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ConvertError(f"{key}_invalid") from None
    if not 0 <= number <= 24 * 3600:                  # NaN also lands here
        raise ConvertError(f"{key}_invalid")
    return number


def _clean_audio(raw: dict) -> dict:
    pick = lambda key, allowed: _pick(raw, key, allowed, AUDIO_BASE)
    spec = {"kind": "audio", "fmt": pick("fmt", AUDIO_FORMATS), "abr": pick("abr", AUDIO_KBPS),
            "ch": pick("ch", CHANNELS), "sr": pick("sr", SAMPLE_RATES), "normalize": pick("normalize", NORMALIZE)}
    try:
        spec["track"] = int(raw.get("track") or 1)
    except (TypeError, ValueError):
        raise ConvertError("track_invalid") from None
    if not 1 <= spec["track"] <= 64:
        raise ConvertError("track_invalid")
    spec["start"], spec["end"] = _number(raw, "start"), _number(raw, "end")
    for key in ("fade_in", "fade_out"):
        spec[key] = _number(raw, key) or 0
        if spec[key] > audio_edit.MAX_FADE:
            raise ConvertError(f"{key}_invalid")
    if spec["fmt"] == "mp3" and spec["sr"] == "96":
        raise ConvertError("sr_invalid")
    return spec


def _clean_image(raw: dict) -> dict:
    pick = lambda key, allowed: _pick(raw, key, allowed, IMAGE_BASE)
    spec = {"kind": "image", "fmt": pick("fmt", IMAGE_FORMATS), "res": pick("res", IMAGE_SIZES),
            "quality": pick("quality", IMAGE_QUALITY), "meta": pick("meta", IMAGE_META),
            "bg": pick("bg", ("white", "black"))}
    for key in ("w", "h"):
        try:
            value = int(raw.get(key, IMAGE_BASE[key]))
        except (TypeError, ValueError):
            raise ConvertError("size_invalid") from None
        if spec["res"] == "custom" and not 16 <= value <= 16000:
            raise ConvertError("size_invalid")
        spec[key] = max(16, min(16000, value))
    return spec


def profile_spec(raw) -> dict:
    """What a profile stores: track, cut and fade apply only to the item they were chosen on."""
    spec = clean_spec(raw)
    if spec["kind"] == "audio":
        spec.update(track=1, start=None, end=None, fade_in=0, fade_out=0)
    elif spec["kind"] == "video" and spec["sub_src"].startswith("o") and spec["sub_src"] != "orig":
        spec["sub_src"] = "auto" if spec["subs"] == "burn" else "all"     # track n belongs to a single file
    return spec


def _adjust(spec: dict, src: dict) -> dict:
    try:
        return audio_edit.adjustments({**spec, "normalize": spec["normalize"] or None}, float(src["duration"] or 0))
    except audio_edit.AudioError as exc:
        raise ConvertError(exc.code) from None


def _validate_audio(spec: dict, src: dict) -> dict:
    if not src["tracks"]:
        raise ConvertError("source_without_audio")
    if spec["track"] > len(src["tracks"]):
        raise ConvertError("track_invalid")
    a = _adjust(spec, src)
    if (src["kind"] == "audio" and len(src["tracks"]) == 1 and spec["fmt"] in _LOSSLESS
            and src["ext"] == extension(spec) and src["tracks"][0]["codec"] == _LOSSLESS_CODEC[spec["fmt"]]
            and spec["ch"] == "orig" and spec["sr"] == "orig" and not spec["normalize"]
            and not a["start"] and a["end"] in (None, src["duration"]) and not a["fade_in"] and not a["fade_out"]):
        raise ConvertError("nothing_changes")
    return spec


def image_size(spec: dict, src: dict) -> tuple[int, int]:
    """Fits in the requested size keeping the aspect ratio; never upscales."""
    w, h = src["width"], src["height"]
    if spec["res"] == "orig":
        return w, h
    box = (spec["w"], spec["h"]) if spec["res"] == "custom" else (int(spec["res"]),) * 2
    scale = min(1.0, box[0] / w, box[1] / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _validate_image(spec: dict, src: dict) -> dict:
    same_format = spec["fmt"] == {"jpeg": "jpg", "tif": "tiff"}.get(src["ext"], src["ext"])
    # in JPEG, WebP and AVIF saving again already changes the size; in PNG and TIFF, lossless, it changes nothing
    if same_format and spec["fmt"] in ("png", "tiff") and spec["meta"] == "keep" \
            and image_size(spec, src) == (src["width"], src["height"]):
        raise ConvertError("nothing_changes")
    return spec


def original_tracks(src: dict) -> list[dict]:
    langs = {v: k for k, v in LANGS.items()}
    return [{"src": f"o{t['n']}", "lang": langs.get(t["language"], "und"), "delay": 0} for t in src["tracks"]]


def clean_tracks(raw, src: dict, externals: dict[int, dict]) -> list[dict]:
    """`externals`: {id: {"path", "codec"}} of the archive audios that can become a track."""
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


def subtitles_of(spec: dict, src: dict) -> list[dict]:
    """Which subtitles go into this output: `{"ref": "t:<language>" | "o<n>", "lang", "path"?, "n"?, "codec"?}`."""
    if spec.get("subs", "none") == "none":
        return []
    primary = str(src.get("primary_lang") or "")
    own = [{"ref": f"t:{key}", "lang": primary if key == "main" else key, "path": path}
           for key, path in sorted(src.get("transcripts", {}).items(), key=lambda kv: (kv[0] != "main", kv[0]))]
    original = [{"ref": f"o{s['n']}", "lang": s["language"] or "", "n": s["n"], "codec": s["codec"], "text": s["text"]}
                for s in src.get("subs", [])]
    want = spec["sub_src"]
    if spec["subs"] == "burn":
        texts = [s for s in original if s["text"]]
        if want == "auto":
            chosen = (own or texts)[:1]
        elif want == "orig":
            chosen = texts[:1]
        else:
            chosen = [s for s in own + original if s["ref"] == want]
        if (chosen and not chosen[0].get("text", True)) or (not chosen and original and not texts and want in ("auto", "orig")):
            raise ConvertError("sub_bitmap")                    # picture subtitles (DVD, Blu-ray) do not go through libass
    else:
        chosen = {"all": original + own, "orig": original}.get(want, [s for s in original + own if s["ref"] == want])
        if spec["cont"] != "mkv":                               # only MKV stores picture subtitles
            usable = [s for s in chosen if s.get("text", True)]
            if chosen and not usable:
                raise ConvertError("sub_bitmap")
            chosen = usable
    if not chosen:
        raise ConvertError("no_subtitles")
    return chosen


def validate(raw_spec, raw_tracks, src: dict, externals: dict[int, dict] | None = None) -> tuple[dict, list[dict]]:
    """Profile + tracks against this original. Refuses what the container does not accept and what changes nothing."""
    externals = externals or {}
    spec = clean_spec(raw_spec)
    kind, have = spec["kind"], src.get("kind", "video")
    if kind != have and not (kind == "audio" and have == "video"):     # audio alone can also come out of a video
        raise ConvertError("kind_not_for_source")
    if kind == "audio":
        return _validate_audio(spec, src), []
    if kind == "image":
        return _validate_image(spec, src), []
    tracks = [] if spec["acodec"] == "none" else clean_tracks(raw_tracks, src, externals)
    if spec["vcodec"] == "orig" and not _copies(COPY_VIDEO, spec["cont"], src["vcodec"]):
        raise ConvertError("copy_video_not_in_container")
    if spec["acodec"] == "orig":
        codecs = {f"o{t['n']}": t["codec"] for t in src["tracks"]} | {f"a{i}": e["codec"] for i, e in externals.items()}
        if not all(_copies(COPY_AUDIO, spec["cont"], codecs[t["src"]]) for t in tracks):
            raise ConvertError("copy_audio_not_in_container")
    if spec["acodec"] != "none" and not tracks and (src["tracks"] or raw_tracks is not None):
        raise ConvertError("no_tracks")
    if spec["subs"] == "burn" and spec["vcodec"] == "orig":
        raise ConvertError("burn_needs_encoding")
    subs = subtitles_of(spec, src)
    originals = [f"o{s['n']}" for s in src.get("subs", [])]
    same_subs = spec["subs"] != "burn" and [s["ref"] for s in subs] == originals
    same = (same_subs and spec["cont"] == src["ext"] and spec["vcodec"] == "orig"
            and (not src["tracks"] if spec["acodec"] == "none" else spec["acodec"] == "orig" and tracks == original_tracks(src)))
    if same:
        raise ConvertError("nothing_changes")
    return spec, tracks


def _size(spec: dict, src: dict) -> tuple[int, int]:
    """Width and height of the generated file (approximate when the aspect ratio is kept)."""
    w, h = src["width"] or 1920, src["height"] or 1080
    if spec["vcodec"] == "orig" or spec["res"] == "orig":
        return w, h
    if spec["res"] == "custom":
        scale = min(spec["w"] / w, spec["h"] / h)
    else:
        scale = int(spec["res"]) / h
    return int(w * scale) // 2 * 2, int(h * scale) // 2 * 2


def upscales(spec: dict, src: dict) -> bool:
    if spec["kind"] != "video":
        return False
    return _size(spec, src)[1] > (src["height"] or 0) > 0


def playable(spec: dict, src: dict) -> bool:
    """Does it play in current browsers? MKV and H.265 are not guaranteed; TIFF does not open."""
    if spec["kind"] != "video":
        return spec["kind"] == "audio" or spec["fmt"] != "tiff"
    codec = src["vcodec"] if spec["vcodec"] == "orig" else spec["vcodec"]
    return codec in {"mp4": ("h264", "av1"), "mov": ("h264",), "webm": ("vp8", "vp9", "av1"), "mkv": ()}[spec["cont"]]


def estimate(spec: dict, tracks: list[dict], src: dict) -> int:
    """Approximate size in bytes. With a fixed bitrate the error is small; by quality it is only an order of magnitude."""
    if spec["kind"] == "audio":
        return _estimate_audio(spec, src)
    if spec["kind"] == "image":
        w, h = image_size(spec, src)
        per_pixel = {"high": 0.35, "balanced": 0.2, "economy": 0.12}[spec["quality"]]
        factor = {"jpg": per_pixel, "webp": per_pixel * 0.7, "avif": per_pixel * 0.5, "png": 1.8, "tiff": 2.0}
        return int(w * h * factor[spec["fmt"]])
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


def _estimate_audio(spec: dict, src: dict) -> int:
    a, track = _adjust(spec, src), src["tracks"][spec["track"] - 1]
    secs = a["length"] if a["length"] is not None else src["duration"]
    channels = int(spec["ch"]) if spec["ch"] != "orig" else (track["channels"] or 2)
    rate = int(float(spec["sr"]) * 1000) if spec["sr"] != "orig" else (track.get("sample_rate") or 48000)
    per_second = {"wav": rate * channels * 2, "wav24": rate * channels * 3,
                  "flac": rate * channels * 1.3}.get(spec["fmt"], int(spec["abr"]) * 1000 / 8)
    return int(per_second * secs)


def build_audio_command(source: str, dst: str, spec: dict, src: dict) -> list[str]:
    """One track into an audio file. Raises audio_edit.AudioError if the excerpt is silent and normalization is requested."""
    track = src["tracks"][spec["track"] - 1]
    rate = int(float(spec["sr"]) * 1000) if spec["sr"] != "orig" else (track.get("sample_rate") or 48000)
    args = audio_edit.command(source, dst, spec["fmt"], spec["track"], spec["ch"] == "1", _adjust(spec, src), rate)
    extra = []
    if spec["fmt"] in ("mp3", "m4a", "opus"):
        extra += ["-b:a", f"{spec['abr']}k"]           # the last one wins: replaces the format default
    if spec["ch"] == "2":
        extra += ["-ac", "2"]
    if spec["sr"] != "orig" and spec["fmt"] != "opus":
        extra += ["-ar", str(rate)]
    return ["ffmpeg", "-y", "-nostdin", "-hide_banner", *args[:-1], *extra, "-progress", "pipe:1", "-nostats", args[-1]]


def _burn_filter(spec: dict, path: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", path):             # path generated by the worker itself
        raise ConvertError("srt_path_unsafe")
    style = [f"FontSize={SUB_SIZES[spec['sub_size']]}", f"PrimaryColour={SUB_COLORS[spec['sub_color']]}",
             f"Alignment={SUB_POSITIONS[spec['sub_pos']]}", "MarginV=24"]
    style += ["BorderStyle=3", "OutlineColour=&H60000000", "Outline=2", "Shadow=0"] if spec["sub_bg"] == "box" \
        else ["BorderStyle=1", "Outline=1"]
    return f"subtitles=filename={path}:force_style='{','.join(style)}'"


def _video_args(spec: dict, src: dict, device: str, burn: str | None = None) -> list[str]:
    codec = spec["vcodec"]
    if codec == "orig":
        tag = ["-tag:v", "hvc1"] if src["vcodec"] == "hevc" and spec["cont"] in ("mp4", "mov") else []
        return ["-c:v", "copy", *tag]
    filters = ["bwdif=mode=send_frame:deint=interlaced"]     # only touches frames marked as interlaced
    if spec["res"] == "custom":
        filters.append(f"scale={spec['w']}:{spec['h']}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos")
    elif spec["res"] == "orig":
        filters.append("scale='trunc(iw/2)*2':'trunc(ih/2)*2'")
    else:
        filters.append(f"scale=-2:{spec['res']}:flags=lanczos")
    if spec["fps"] not in ("orig", "cfr"):
        filters.append(f"fps={spec['fps']}")
    if burn:                                                  # after the final size, so the text comes out sharp
        filters.append(_burn_filter(spec, burn))
    out = ["-vf", ",".join(filters)]
    # a constant-rate original comes out constant (a packet without pts made ffmpeg lose a frame); variable only if requested
    if src.get("rate") and (spec["fps"] == "cfr" or (spec["fps"] == "orig" and src.get("fps_mode") == "cfr")):
        out += ["-r", src["rate"], "-fps_mode", "cfr"]
    elif spec["fps"] == "orig" and src.get("fps_mode") == "vfr":
        out += ["-fps_mode", "vfr"]           # without this some ffmpeg versions repeat frames
    if codec == "prores":
        return out + ["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le"]
    fixed = spec["rate"] in BITRATES
    if codec in ("h264", "h265"):
        eff = {"codec": codec, "speed": "medium", "crf": _CRF[codec]["balanced" if fixed else spec["rate"]]}
        args = conversion.video_args(eff, device)
        if fixed:                                            # swaps constant quality for the bitrate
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
                  externals: dict[int, dict] | None = None, device: str = "cpu",
                  burn: str | None = None) -> list[str]:
    externals = externals or {}
    inputs, maps, per_track = ["-i", source], [], []
    used, external = 1, False
    for i, track in enumerate(tracks):
        ref, delay = track["src"], track["delay"]
        path, stream = (source, int(ref[1:]) - 1) if ref[0] == "o" else (externals[int(ref[1:])]["path"], 0)
        external = external or ref[0] == "a"
        filters = []
        if spec["acodec"] == "orig" and (delay or ref[0] == "a"):   # when copying: the delay goes on the input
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
            if spec["acodec"] == "opus":      # libopus refuses some layouts, such as 5.1(side)
                filters.append("aformat=channel_layouts=7.1|5.1|stereo|mono")
        if filters:
            per_track += [f"-filter:a:{i}", ",".join(filters)]
        per_track += [f"-metadata:s:a:{i}", f"language={LANGS[track['lang']]}",
                      f"-disposition:a:{i}", "default" if i == 0 else "0"]
    subtitles = []
    if spec["subs"] == "embed":
        for i, item in enumerate(subtitles_of(spec, src)):
            if "path" in item:
                inputs += ["-i", item["path"]]
                maps += ["-map", f"{used}:0"]
                used += 1
            else:
                maps += ["-map", f"0:s:{item['n'] - 1}"]
            codec = _SUB_CODEC[spec["cont"]]
            if spec["cont"] == "mkv" and "path" not in item:
                codec = "copy" if item["codec"] != "mov_text" else "srt"
            lang = LANGS.get(item["lang"][:2], item["lang"] if len(item["lang"]) == 3 else "und")
            subtitles += [f"-c:s:{i}", codec, f"-metadata:s:s:{i}", f"language={lang}", f"-disposition:s:{i}", "0"]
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
            audio += ["-ar", "48000"]         # Opus only works at 48 kHz
        elif spec["sr"] != "orig":
            audio += ["-ar", str(int(float(spec["sr"]) * 1000))]
    tail = ["-t", f"{src['duration']:.3f}"] if external and src["duration"] else []      # audio longer than the video is cut
    if spec["cont"] in ("mp4", "mov"):
        tail += ["-movflags", "+faststart"]
    return ["ffmpeg", "-y", "-nostdin", *inputs, "-map", "0:V:0", *maps, "-map_metadata", "0",
            *_video_args(spec, src, device, burn), *audio, *per_track, *subtitles, *tail, "-progress", "pipe:1", "-nostats", dst]
