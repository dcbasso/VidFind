# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Downloader service: downloads the queued links with yt-dlp, moves them to RAW/ and creates the indexing job."""

from __future__ import annotations

import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared.db import (
    claim_next_download,
    create_job,
    finish_download,
    get_download,
    init_db,
    requeue_running_downloads,
    update_download,
    upsert_video,
)
from shared.downloads import DownloadError, build_command, check_public_host, classify_error, cookies_path
from shared.media import ensure_proxy_resolution, probe_video, sanitize_filename

VIDEOS_PATH = os.environ.get("VIDEOS_PATH", "/videos")
AUTO_UPDATE = os.environ.get("YTDLP_AUTO_UPDATE", "true").strip().lower() in ("1", "true", "yes", "on")
MAX_FILESIZE = os.environ.get("DOWNLOAD_MAX_FILESIZE", "").strip() or "10G"
VIDEO_EXTS = {".mp4", ".mov", ".mkv"}
POLL_SECONDS = 2
TIMEOUT_SECONDS = 3 * 3600
UPDATE_EVERY = 24 * 3600
MIN_FREE_BYTES = 2 * 1024 ** 3


class Canceled(Exception):
    pass


class Failed(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _tmp_root() -> Path:
    # inside the archive (hidden folder, ignored by the indexer): the final move is a rename on the same disk
    return Path(VIDEOS_PATH) / ".downloads"


def update_ytdlp() -> None:
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-cache-dir", "-U",
                            "yt-dlp[default,curl-cffi,deno]"], capture_output=True, text=True, timeout=300)
        if r.returncode:
            print(f"⚠️  yt-dlp not updated: {r.stderr.strip()[-300:]}", flush=True)
        v = subprocess.run([sys.executable, "-m", "yt_dlp", "--version"], capture_output=True, text=True, timeout=60)
        print(f"📦 yt-dlp {v.stdout.strip()}", flush=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"⚠️  yt-dlp not updated: {e}", flush=True)


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _stop(proc: subprocess.Popen) -> None:
    """Ends yt-dlp and its children (ffmpeg, deno): they are all in the session created for it."""
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue


def run_ytdlp(cmd: list[str], download_id: int) -> list[str]:
    """Runs yt-dlp following progress and cancellation; returns the finished files."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", stdin=subprocess.DEVNULL, start_new_session=True)
    lines: queue.Queue = queue.Queue()

    def pump():
        for line in proc.stdout:
            lines.put(line.rstrip("\n"))
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    files: list[str] = []
    errors: list[str] = []
    too_big = False
    started = last_check = time.monotonic()
    last_write = 0.0
    try:
        while True:
            now = time.monotonic()
            if now - last_check >= 1:
                last_check = now
                d = get_download(download_id, None)
                if not d or d["status"] != "running":
                    raise Canceled()
                if now - started > TIMEOUT_SECONDS:
                    raise Failed("timeout")
            try:
                line = lines.get(timeout=1)
            except queue.Empty:
                continue
            if line is None:
                break
            if line.startswith("@P|"):
                done, total, estimate, speed = (_num(x) for x in line[3:].split("|"))
                total = total or estimate
                if done and total and now - last_write >= 1:
                    last_write = now
                    update_download(download_id, progress_pct=min(99.0, done / total * 100), speed_bps=speed)
            elif line.startswith("@T|"):
                site, _, title = line[3:].partition("|")
                update_download(download_id, site=site[:60], title=title[:300])
            elif line.startswith("@F|"):
                files.append(line[3:])
            elif line.startswith("ERROR:"):
                errors.append(line[6:].strip())
            elif "larger than max-filesize" in line:
                too_big = True
        code = proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            _stop(proc)
    if files:       # in a playlist, an item with an error does not discard those that worked
        return files
    if errors:
        raise Failed(classify_error(errors[-1]), errors[-1][:500])
    if too_big:
        raise Failed("too_large")
    raise Failed("failed", f"yt-dlp exit {code}") if code else Failed("no_video")


def _final_name(path: Path) -> str:
    # "pão" → "pao" (and not "p_o"): remove the accents before the default cleanup
    ascii_name = unicodedata.normalize("NFKD", path.name).encode("ascii", "ignore").decode()
    stem = Path(ascii_name).stem.strip(" .-_") or "video"
    return sanitize_filename(f"{stem}{path.suffix.lower()}")


def ingest(path: Path, d: dict) -> int | None:
    """Moves to RAW/<folder>, catalogs and queues the indexing (same path as upload). None = not a video."""
    opts = d["options"]
    folder = opts["folder"]
    dest_dir = Path(VIDEOS_PATH) / "RAW" / folder
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / _final_name(path)
    if dest.exists():
        dest = dest_dir / f"{dest.stem}_{uuid.uuid4().hex[:6]}{dest.suffix}"
    probe = probe_video(path) or {}
    info = probe.get("video") or {}
    if not info:
        return None
    shutil.move(str(path), str(dest))
    video = upsert_video(
        raw_path=str(dest), play_path=str(dest), folder=f"RAW/{folder}", name=dest.stem,
        duration=probe.get("duration"), width=info.get("width"), height=info.get("height"), fps=info.get("fps"),
        size_bytes=dest.stat().st_size, primary_lang=opts["primary_lang"], created_by=d["user_id"],
    )
    create_job(video_id=video["id"], created_by=d["user_id"], options={
        "primary_lang": opts["primary_lang"],
        "extra_langs": opts["extra_langs"],
        "generate_subtitles": opts["generate_subtitles"],
        "generate_scenes": opts["generate_scenes"],
        "timebox_interval": opts["timebox_interval"],
        "conversions": opts.get("conversions") or [],
        "resolutions": [] if "conversions" in opts else ensure_proxy_resolution(opts["resolutions"], info.get("height")),
    })
    return video["id"]


def process(d: dict) -> None:
    print(f"⬇️  Download #{d['id']} started", flush=True)
    work = _tmp_root() / str(d["id"])
    shutil.rmtree(work, ignore_errors=True)
    cookies_copy = None
    video_ids: list[int] = []
    try:
        work.mkdir(parents=True)
        if shutil.disk_usage(work).free < MIN_FREE_BYTES:
            raise Failed("disk_full")
        try:
            check_public_host(d["url"])
        except DownloadError as e:
            raise Failed(str(e))
        if cookies_path().is_file():
            # yt-dlp rewrites the cookie file: it works on a copy, outside the shared archive
            cookies_copy = cookies_path().with_name(f"downloader-cookies-{d['id']}.run")
            shutil.copy(cookies_path(), cookies_copy)
        cmd = build_command(d["url"], d["options"], str(work), str(cookies_copy) if cookies_copy else None, MAX_FILESIZE)
        files = run_ytdlp(cmd, d["id"])
        current = get_download(d["id"], None)
        if not current or current["status"] != "running":
            raise Canceled()
        for f in files:
            p = Path(f)
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS and p.resolve().is_relative_to(work.resolve()):
                vid = ingest(p, d)
                if vid:
                    video_ids.append(vid)
        if not video_ids:
            raise Failed("no_video")
        finish_download(d["id"], "completed", video_ids)
        print(f"✅ Download #{d['id']}: {len(video_ids)} video(s) in the indexing queue", flush=True)
    except Canceled:
        print(f"🛑 Download #{d['id']} canceled", flush=True)
    except Failed as e:
        finish_download(d["id"], "failed", video_ids, e.code, str(e))
        print(f"❌ Download #{d['id']}: {e.code}", flush=True)
    except Exception as e:
        finish_download(d["id"], "failed", video_ids, "failed", str(e)[:500])
        print(f"❌ Download #{d['id']}: {e}", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if cookies_copy:
            cookies_copy.unlink(missing_ok=True)


def main() -> None:
    init_db()
    if AUTO_UPDATE:
        update_ytdlp()
    last_update = time.monotonic()
    for leftover in cookies_path().parent.glob("downloader-cookies-*.run"):   # left over from a power cut
        leftover.unlink(missing_ok=True)
    n = requeue_running_downloads()
    if n:
        print(f"🔄 {n} download(s) resumed after restart", flush=True)
    print("🚀 Downloader ready", flush=True)
    while True:
        d = claim_next_download()
        if d:
            process(d)
            continue
        if AUTO_UPDATE and time.monotonic() - last_update >= UPDATE_EVERY:
            update_ytdlp()
            last_update = time.monotonic()
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
