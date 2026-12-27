# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Video (phase 4): narration by the `tts` service and scene assembly with ffmpeg.

Each scene becomes a segment with the same format (size, 24 fps, H.264 + AAC): the animated clip,
if there is one, or the frame with a slow zoom. Then the segments are joined without re-encoding.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import requests

SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960)}
FPS = 24
# Kokoro voices by content language (the first one is the default)
VOICES = {"pt-BR": ("pf_dora", "pm_alex", "pm_santa"), "en": ("af_heart", "am_adam"),
          "es": ("ef_dora", "em_alex", "em_santa")}
TRANSITIONS = ("none", "fade")
FADE = 0.4
# soundtrack uploaded by the person: extension -> format forced in ffmpeg (no playlist that reads other files)
MUSIC_FORMATS = {"mp3": "mp3", "m4a": "mov", "ogg": "ogg", "wav": "wav", "flac": "flac"}
MAX_MUSIC = 20 * 1024 * 1024
MUSIC_VOLUME = 0.25
AUDIOBOOK_FORMATS = ("m4b", "mp3")
CHUNK = 1500            # characters per request to tts
TTS_LANG = {"pt-BR": "pt-br", "en": "en-us", "es": "es"}


class VideoError(RuntimeError):
    """Short code shown on screen."""


def music_kind(head: bytes) -> str | None:
    """Extension from the first bytes."""
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE6 in (0xE2, 0xE4, 0xE6)):
        return "mp3"
    if head[4:8] == b"ftyp":
        return "m4a"
    if head.startswith(b"OggS"):
        return "ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"fLaC"):
        return "flac"
    return None


def music_file(folder: Path) -> Path | None:
    return next((p for p in (folder / f"music.{ext}" for ext in MUSIC_FORMATS) if p.is_file()), None)


def tts_url() -> str:
    return (os.environ.get("TTS_URL") or "").rstrip("/")


def tts_ready() -> bool:
    if not tts_url():
        return False
    try:
        return requests.get(f"{tts_url()}/health", timeout=3).status_code == 200
    except requests.RequestException:
        return False


def speak(text: str, voice: str, language: str, out: Path) -> float:
    """Writes the WAV and returns the duration in seconds."""
    try:
        r = requests.post(f"{tts_url()}/tts", timeout=300,
                          json={"text": text, "voice": voice, "lang": TTS_LANG[language]})
        r.raise_for_status()
    except requests.RequestException as e:
        raise VideoError(f"tts_failed: {e.__class__.__name__}") from e
    out.write_bytes(r.content)
    with wave.open(str(out), "rb") as w:
        return w.getnframes() / w.getframerate()


def _ffmpeg(args: list[str], cwd: Path) -> None:
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", *args], cwd=cwd, capture_output=True,
                       timeout=900)
    if r.returncode:
        raise VideoError("ffmpeg_failed: " + r.stderr.decode(errors="replace")[-300:])


def _duration(path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout)
    except ValueError as e:
        raise VideoError("ffmpeg_failed: ffprobe") from e


def _timestamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


MAX_CLIP = 60          # seconds of an excerpt taken from the archive
FRAME_WIDTH = 1920


def grab_frame(src: str, seconds: float, out: Path) -> None:
    """A frame of the video, at the original resolution (up to Full HD), in PNG."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(["-ss", f"{seconds:.3f}", "-i", str(src), "-frames:v", "1", "-vf",
             f"scale=trunc(iw*sar/2)*2:ih,scale='min({FRAME_WIDTH},iw)':-2,setsar=1", str(out.resolve())], out.parent)
    if not out.is_file():
        raise VideoError("ffmpeg_failed: sem quadro neste instante")


def last_frame(src: str, out: Path, end: float = 0) -> None:
    """The last frame of an animation (or the one at the `end` point, if it was cut): where the next one starts from."""
    if end and end < _duration(src):
        return grab_frame(src, max(end - 1 / FPS, 0), out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # each frame of the last second overwrites the previous one: the last one remains
    _ffmpeg(["-sseof", "-1", "-i", str(Path(src).resolve()), "-update", "1", str(out.resolve())], out.parent)
    if not out.is_file():
        raise VideoError("ffmpeg_failed: sem quadro neste instante")


def image_size(path: str) -> tuple[int, int]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
    try:
        width, height = r.stdout.strip().split(",")[:2]
        return int(width), int(height)
    except ValueError:
        raise VideoError("image_invalid")


def convert_image(src: str, out: Path, size: tuple[int, int] | None = None) -> None:
    """Converts (PNG, JPEG or WebP, by the extension of `out`) and, if requested, resizes with Lanczos."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src)]
    if size:
        cmd += ["-vf", f"scale={size[0]}:{size[1]}:flags=lanczos"]
    if out.suffix == ".jpg":
        cmd += ["-q:v", "2"]
    elif out.suffix == ".webp":
        cmd += ["-quality", "92"]
    r = subprocess.run([*cmd, "-frames:v", "1", str(out)], capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not out.is_file():
        raise VideoError("convert_failed: " + r.stderr[-200:])


def cut_clip(src: str, start: float, end: float, out: Path) -> None:
    """Copies the excerpt (with audio) into an MP4 that plays in the browser. The original does not change."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(["-ss", f"{start:.3f}", "-i", str(src), "-t", f"{end - start:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
             "-vf", "scale=trunc(iw*sar/2)*2:ih,scale='min(1920,iw)':-2,setsar=1,format=yuv420p",
             "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", str(out.resolve())], out.parent)


def _has_audio(path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of",
                        "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
    return bool(r.stdout.strip())


def segment(index: int, scene: dict, size: tuple[int, int], work: Path, spec: dict) -> float:
    """Generates `work/seg<index>.mp4`. `scene`: image|clip (path), seconds, lines [str], keep_audio
    (archive excerpt: lasts as long as the excerpt lasts and keeps the sound, lower under the narration)."""
    width, height = size
    seconds, audio, narration = float(scene["seconds"]), None, " ".join(scene["lines"]).strip()
    original = bool(scene.get("keep_audio") and scene.get("clip"))
    cut_start, cut_end = scene.get("trim") or (0, 0)
    if original:
        length = _duration(scene["clip"])
        cut_start = min(cut_start, max(length - 0.5, 0))
        seconds = (min(cut_end, length) if cut_end > cut_start else length) - cut_start
    if narration and spec["narration"]:
        audio = work / f"voice{index}.wav"
        seconds = max(seconds, speak(narration, spec["voice"], spec["language"], audio) + 0.6)
    frames = int(round(seconds * FPS))
    cover = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    if scene.get("clip"):
        source = ["-i", str(scene["clip"])]
        start, end = scene.get("trim") or (0, 0)
        cut = ""
        if start or end:
            # the excerpt may be shorter than requested (scene shortened after animating)
            start = min(start, max(_duration(scene["clip"]) - 0.5, 0))
            cut = f"trim=start={start:.3f}" + (f":end={end:.3f}" if end > start else "") + ",setpts=PTS-STARTPTS,"
        video = f"{cut}{cover},fps={FPS},tpad=stop_mode=clone:stop_duration={seconds:.3f}"
    else:
        # upscale before zoompan: without slack the movement shakes
        source = ["-i", str(scene["image"])]
        video = (f"scale={width * 3}:{height * 3}:force_original_aspect_ratio=increase,"
                 f"crop={width * 3}:{height * 3},"
                 f"zoompan=z='1+0.08*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:"
                 f"s={width}x{height}:fps={FPS}")
    if narration and spec["subtitles"]:
        (work / f"sub{index}.srt").write_text(
            f"1\n{_timestamp(0)} --> {_timestamp(seconds)}\n{narration}\n", encoding="utf-8")
        # relative name (cwd=work): the filter needs no path escaping
        video += f",subtitles=sub{index}.srt:force_style='FontSize=16,MarginV=24,Outline=1'"
    if spec.get("transition") == "fade":        # after the subtitles, so they fade out together
        video += f",fade=t=in:st=0:d={FADE},fade=t=out:st={max(seconds - FADE, 0):.3f}:d={FADE}"
    sound = ["-i", str(audio)] if audio else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    mix = "[1:a]apad[a]"
    if original and _has_audio(scene["clip"]):
        trim = f"atrim=start={cut_start:.3f}" + (f":end={cut_end:.3f}" if cut_end > cut_start else "")
        own = f"[0:a]{trim},asetpts=PTS-STARTPTS,aresample=48000"
        mix = (f"{own},volume={MUSIC_VOLUME}[o];[1:a]aresample=48000[n];"
               "[o][n]amix=inputs=2:duration=longest:normalize=0,apad[a]") if audio else f"{own},apad[a]"
    _ffmpeg([*source, *sound, "-filter_complex", f"[0:v]{video},format=yuv420p[v];{mix}",
             "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.3f}", "-r", str(FPS), "-c:v", "libx264", "-crf", "20",
             "-preset", "medium", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", f"seg{index}.mp4"],
            work)
    return seconds


def _add_music(music: Path, seconds: float, work: Path) -> None:
    """Soundtrack repeated until the end, low, lower still while there is speech. The picture is not re-encoded."""
    mix = ("[0:a]asplit[voice][key];"
           f"[1:a]aresample=48000,volume={MUSIC_VOLUME}[m];"
           "[m][key]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[duck];"
           f"[duck]afade=t=out:st={max(seconds - 2, 0):.3f}:d=2[bg];"
           "[voice][bg]amix=inputs=2:duration=first:normalize=0[a]")
    _ffmpeg(["-i", "final.mp4", "-stream_loop", "-1", "-f", MUSIC_FORMATS[music.suffix[1:]], "-i",
             str(music.resolve()), "-filter_complex", mix, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "160k", "-t", f"{seconds:.3f}", "-movflags", "+faststart", "mixed.mp4"], work)
    os.replace(work / "mixed.mp4", work / "final.mp4")


def assemble(spec: dict, out: Path, music: Path | None = None) -> None:
    """`spec`: format, language, voice, narration, subtitles, scenes[...]. Writes the MP4 to `out`."""
    size = SIZES[spec["format"]]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        seconds = 0.0
        for i, scene in enumerate(spec["scenes"]):
            seconds += segment(i, scene, size, work, spec)
        (work / "list.txt").write_text("".join(f"file 'seg{i}.mp4'\n" for i in range(len(spec["scenes"]))))
        _ffmpeg(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "-movflags", "+faststart",
                 "final.mp4"], work)
        if music:
            _add_music(music, seconds, work)
        os.replace(work / "final.mp4", out)


def chunks(text: str, limit: int = CHUNK) -> list[str]:
    """Splits into pieces tts accepts, without cutting a sentence (only word by word if it does not fit)."""
    out: list[str] = []
    for paragraph in filter(None, (p.strip() for p in text.split("\n"))):
        current = ""
        for piece in re.split(r"(?<=[.!?…;:])\s+", paragraph):
            for part in ([piece] if len(piece) <= limit else piece.split()):
                if current and len(current) + 1 + len(part) > limit:
                    out.append(current)
                    current = ""
                current = f"{current} {part}".strip()[:limit]
        if current:
            out.append(current)
    return out


def _meta(value: str) -> str:
    """Escaping of the FFMETADATA format."""
    return re.sub(r"([=;#\\\n])", r"\\\1", value)


def audiobook(spec: dict, out: Path, cover: Path | None = None) -> None:
    """`spec`: format, voice, language, title, author, comment, chapters [{title, text}]. A single file,
    with chapter marks (M4B and MP3)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        marks, rate = [], 0
        with wave.open(str(work / "all.wav"), "wb") as book:
            total = 0

            def say(text: str, pause: float) -> None:
                nonlocal rate, total
                speak(text, spec["voice"], spec["language"], work / "part.wav")
                with wave.open(str(work / "part.wav"), "rb") as part:
                    if not rate:
                        rate = part.getframerate()
                        book.setnchannels(part.getnchannels()), book.setsampwidth(part.getsampwidth())
                        book.setframerate(rate)
                    book.writeframes(part.readframes(part.getnframes()))
                    silence = int(rate * pause)
                    book.writeframes(b"\0" * silence * part.getsampwidth() * part.getnchannels())
                    total += part.getnframes() + silence

            say(". ".join(filter(None, (spec["title"], spec["author"]))), 1.2)
            for chapter in spec["chapters"]:
                start = total
                if chapter["title"]:
                    say(chapter["title"], 0.8)
                for piece in chunks(chapter["text"]):
                    say(piece, 0.4)
                marks.append((chapter["title"], start, total))
        lines = [";FFMETADATA1", f"title={_meta(spec['title'])}", f"artist={_meta(spec['author'])}",
                 f"comment={_meta(spec['comment'])}", "genre=Audiobook"]
        for i, (title, start, end) in enumerate(marks, 1):
            lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start * 1000 // rate}", f"END={end * 1000 // rate}",
                      f"title={_meta(title or str(i))}"]
        (work / "meta.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        args = ["-i", "all.wav", "-f", "ffmetadata", "-i", "meta.txt"]
        if cover:
            args += ["-i", str(cover.resolve())]
        args += ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1"]
        if cover:
            args += ["-map", "2:v", "-c:v", "mjpeg", "-disposition:v", "attached_pic"]
        codec = (["-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", "-f", "mp4"] if spec["format"] == "m4b"
                 else ["-c:a", "libmp3lame", "-b:a", "96k", "-f", "mp3"])
        _ffmpeg([*args, *codec, "book.out"], work)
        os.replace(work / "book.out", out)
