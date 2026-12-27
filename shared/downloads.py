# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Downloader rules common to web and the service: URL, options, cookies and yt-dlp command."""

from __future__ import annotations

import http.cookiejar
import ipaddress
import os
import re
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

from shared.db import SUPPORTED_LANGUAGES, get_db_path
from shared.media import sanitize_rel_folder

QUALITIES = ("best", "2160", "1440", "1080", "720", "480")
RESOLUTIONS = ("4k", "1080p", "720p")
MAX_URLS = 20
MAX_ITEMS = 25          # ceiling of videos per link (carousel, playlist, profile)
MAX_COOKIES_BYTES = 1024 * 1024
DEFAULT_FOLDER = "Downloads"


class DownloadError(ValueError):
    """Invalid input; the message is the API error code."""


def clean_url(raw) -> str:
    """Only http(s) to a public domain. The service's isolated network is the second barrier."""
    url = str(raw or "").strip()
    if not url or len(url) > 2048 or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise DownloadError("url_invalid")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # ValueError if invalid
    except ValueError:
        raise DownloadError("url_invalid")
    if parts.scheme.lower() not in ("http", "https") or parts.username or parts.password:
        raise DownloadError("url_invalid")
    try:
        ipaddress.ip_address(host)
        raise DownloadError("url_not_allowed")
    except DownloadError:
        raise
    except ValueError:
        pass
    # no dot = container/machine name; numeric TLD = disguised IP (127.1, 0x7f.1)
    if "." not in host or not re.search(r"[a-z]", host.rsplit(".", 1)[-1]) or re.search(r"\.0x[0-9a-f]+$", host) \
            or host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa")):
        raise DownloadError("url_not_allowed")
    return url


def check_public_host(url: str) -> None:
    """Refuses a domain that points to the local network: from there, the server's published ports are reachable."""
    try:
        infos = socket.getaddrinfo(urlsplit(url).hostname, None)
    except OSError:
        return      # without DNS: yt-dlp returns the network error
    if any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
        raise DownloadError("url_not_allowed")


def clean_urls(raw) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split()
    if not isinstance(raw, list):
        raise DownloadError("urls_required")
    urls = list(dict.fromkeys(clean_url(u) for u in raw if str(u or "").strip()))
    if not urls:
        raise DownloadError("urls_required")
    if len(urls) > MAX_URLS:
        raise DownloadError("too_many_urls")
    return urls


def clean_options(b: dict, default_lang: str = "pt-BR", default_interval: int | str = 10) -> dict:
    quality = str(b.get("quality") or "1080")
    if quality not in QUALITIES:
        raise DownloadError("quality_invalid")
    lang = b.get("primary_lang") or default_lang
    if lang not in SUPPORTED_LANGUAGES:
        raise DownloadError("lang_invalid")
    extra = b.get("extra_langs") or []
    if not isinstance(extra, list) or any(x not in SUPPORTED_LANGUAGES for x in extra):
        raise DownloadError("lang_invalid")
    resolutions = b.get("resolutions") or []
    if not isinstance(resolutions, list) or any(r not in RESOLUTIONS for r in resolutions):
        raise DownloadError("resolution_invalid")
    try:
        interval = max(2, min(10, int(b.get("timebox_interval") or default_interval)))
    except (TypeError, ValueError):
        raise DownloadError("interval_invalid")
    return {
        "quality": quality,
        "folder": sanitize_rel_folder(str(b.get("folder") or "")) or DEFAULT_FOLDER,
        "all_items": b.get("all_items") is True,
        "primary_lang": lang,
        "extra_langs": [x for x in SUPPORTED_LANGUAGES if x in extra and x != lang],
        "resolutions": [r for r in RESOLUTIONS if r in resolutions],
        "timebox_interval": interval,
        "generate_subtitles": b.get("generate_subtitles") is not False,
        "generate_scenes": b.get("generate_scenes") is not False,
    }


# ── Cookies (optional; Instagram usually requires login) ─────────────────────

def cookies_path() -> Path:
    return Path(get_db_path()).parent / "downloader-cookies.txt"


def _load_jar(path: Path) -> http.cookiejar.MozillaCookieJar:
    jar = http.cookiejar.MozillaCookieJar(str(path))
    jar.load(ignore_discard=True, ignore_expires=True)
    return jar


def save_cookies(text: str) -> None:
    if not isinstance(text, str) or not text.strip():
        raise DownloadError("cookies_invalid")
    if len(text.encode("utf-8")) > MAX_COOKIES_BYTES:
        raise DownloadError("cookies_too_large")
    dest = cookies_path()
    tmp = dest.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    # 0600 from creation: the file is equivalent to a password
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(text.replace("\r\n", "\n").strip() + "\n")
    try:
        if not len(_load_jar(tmp)):
            raise DownloadError("cookies_invalid")
        os.replace(tmp, dest)
    except (http.cookiejar.LoadError, ValueError):
        raise DownloadError("cookies_invalid")
    finally:
        tmp.unlink(missing_ok=True)


def delete_cookies() -> None:
    cookies_path().unlink(missing_ok=True)


def cookies_status() -> dict:
    """Only the domains; the values never leave the server."""
    try:
        domains = sorted({c.domain.lstrip(".") for c in _load_jar(cookies_path())})
    except (OSError, http.cookiejar.LoadError, ValueError):
        domains = []
    return {"configured": bool(domains), "domains": domains}


# ── yt-dlp ───────────────────────────────────────────────────────────────────

def build_command(url: str, options: dict, work_dir: str, cookies: str | None = None,
                  max_filesize: str = "10G") -> list[str]:
    q = options.get("quality", "1080")
    # `res` uses the smaller side, so it also works for vertical video. H.264/AAC plays in any browser.
    sort = ("res" if q == "best" else f"res:{q}") + ",vcodec:h264,acodec:aac"
    cmd = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-simulate", "--newline", "--progress",
        # without the generic extractor: only sites known to yt-dlp, never any arbitrary page
        "--use-extractors", "default,-generic",
        "--format", "bv*+ba/b", "--format-sort", sort,
        "--merge-output-format", "mp4/mkv", "--remux-video", "mp4>mp4/mov>mov/mkv",
        "--match-filters", "!is_live", "--max-filesize", max_filesize,
        "--playlist-items", f"1:{MAX_ITEMS}" if options.get("all_items") else "1",
        "--yes-playlist" if options.get("all_items") else "--no-playlist",
        "--socket-timeout", "30", "--retries", "5", "--no-mtime", "--no-cache-dir",
        "--paths", work_dir, "--output", "%(title).100B-%(id).40B.%(ext)s",
        "--progress-template", "download:@P|%(progress.downloaded_bytes)s|%(progress.total_bytes)s"
                               "|%(progress.total_bytes_estimate)s|%(progress.speed)s",
        "--print", "before_dl:@T|%(extractor_key)s|%(title)s",
        "--print", "after_move:@F|%(filepath)s",
    ]
    if cookies:
        cmd += ["--cookies", cookies]
    return cmd + ["--", url]


_ERRORS = (
    ("unsupported_url", r"unsupported url|no suitable extractor"),
    ("login_required", r"log.?in|sign in|cookies|authenticat|private|empty media response|http error 401"),
    ("rate_limited", r"429|too many requests|rate.?limit"),
    ("geo_blocked", r"not available (in|from) your|geo.?restrict|in your country"),
    ("drm", r"\bdrm\b"),
    ("blocked", r"http error 403|ip address is blocked|captcha"),
    ("unavailable", r"unavailable|not exist|removed|deleted|http error 404|not found"),
)


def classify_error(message: str) -> str:
    low = message.lower()
    return next((code for code, rx in _ERRORS if re.search(rx, low)), "failed")
