# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Library: joins the technical data to the catalog videos, filters, sorts and paginates.

Receives the already built list (catalog + search) so that it also applies to old videos that only exist in the index.
The filter lives here, not in the route, so that the assistant answers with the same result as the screen."""

from __future__ import annotations

import json

import requests

from shared import collections_registry as collections
from shared import audio_meta, audio_quality, fields, review, tags, tech
from shared.db import get_db, list_catalog_videos
from shared.media import is_audio, is_image

PER_PAGE, MAX_PER_PAGE = 48, 200
FILTERS = ("kind", "quality", "rights", "role", "folder", "tag", "resolution", "fpsmode", "audio", "vcodec", "acodec", "alang", "slang", "lang", "status", "review", "field")
SORTS = ("name", "-name", "-created", "created", "-duration", "duration", "-size", "size", "-resolution", "resolution")
_RANK = {"4k": 4, "fhd": 3, "hd": 2, "sd": 1}


def _index_docs(url: str, headers: dict, index: str):
    """All documents of the index (video and language). Search would stop at 1000 results."""
    offset = 0
    while True:
        r = requests.post(f"{url}/indexes/{index}/documents/fetch", headers=headers, timeout=30,
                          json={"fields": ["video_path", "video_name", "folder", "lang"], "limit": 5000, "offset": offset})
        r.raise_for_status()
        docs = r.json().get("results", [])
        if not docs:
            return
        yield from docs
        offset += len(docs)


def listing(url: str, headers: dict, indexes: tuple[str, str] = ("videos", "video_scenes")) -> list[dict]:
    """SQLite catalog (including those still processing) added to what only exists in the search index.

    `indexes` = (speech, scenes). A database or search failure does not bring down the other source."""
    seen = {}

    def legacy(h: dict) -> dict:
        return {"video_id": None, "video_path": h["video_path"], "raw_path": None, "video_name": h.get("video_name"),
                "folder": h.get("folder"), "primary_lang": "pt-BR", "segment_count": 0, "tags": [], "langs": [],
                "review": None, "open_comments": 0, "fields": [], "created_at": None, "job_id": None, "job_status": "completed", "job_progress": 100.0, "job_step": None}

    try:                                    # the catalog makes a freshly uploaded video show up right away
        tagged = tags.by_video()
        for v in list_catalog_videos():
            vp = v["play_path"]
            seen[vp] = {
                "video_id": v["id"], "video_path": vp, "raw_path": v["raw_path"], "video_name": v["name"],
                "folder": v["folder"], "primary_lang": v["primary_lang"], "segment_count": 0,
                "tags": tagged.get(v["id"], []), "langs": [],
                "review": None, "open_comments": 0, "fields": [], "created_at": v["created_at"],
                "job_id": v.get("latest_job_id"), "job_status": v.get("job_status"),
                "job_progress": v.get("job_progress"), "job_step": v.get("job_current_step"),
            }
    except Exception:
        seen = {}

    try:                                    # separate: without the comments the catalog stays whole
        statuses, opened = review.by_video()
        for item in seen.values():
            item["review"], item["open_comments"] = statuses.get(item["video_id"]), opened.get(item["video_id"], 0)
    except Exception:
        pass

    try:                                    # same for the custom fields
        filled = fields.by_video()
        for item in seen.values():
            item["fields"] = filled.get(item["video_id"], [])
    except Exception:
        pass

    for index in indexes:
        try:
            for h in _index_docs(url, headers, index):
                vp = h.get("video_path")
                if not vp:
                    continue
                item = seen.get(vp) or seen.setdefault(vp, legacy(h))
                lang = h.get("lang") or "pt-BR"
                if lang not in item["langs"]:
                    item["langs"].append(lang)
                if index == indexes[0]:
                    item["segment_count"] += 1
        except Exception:        # index down or not created yet: the catalog keeps showing up
            pass
    return list(seen.values())


def status_of(job_status: str | None) -> str:
    if job_status in ("queued", "running", "paused", "canceling"):
        return "processing"
    return "failed" if job_status in ("failed", "canceled") else "ready"


def attach_tech(videos: list[dict], db_path: str | None = None) -> list[dict]:
    """Adds `tech` (or None, if not read yet) and `status` to each video."""
    conn = get_db(db_path)
    try:
        rows = {r["video_id"]: r for r in conn.execute("SELECT * FROM video_tech")}
        tracks: dict[int, list[dict]] = {}
        for r in conn.execute("SELECT * FROM video_audio_tracks ORDER BY video_id, position"):
            tracks.setdefault(r["video_id"], []).append(
                {k: r[k] for k in ("codec", "channels", "channel_layout", "sample_rate", "language")})
    finally:
        conn.close()
    quality = audio_quality.by_video(db_path)
    rights, roles = audio_meta.rights_by_video(db_path), audio_meta.all_tracks(db_path)
    for v in videos:
        v["status"] = status_of(v.get("job_status"))
        v["quality"] = quality.get(v.get("video_id"))
        v["rights"] = rights.get(v.get("video_id"), "none")
        v["roles"] = sorted({t["role"] for (vid, _), t in roles.items() if vid == v.get("video_id") and t["role"]})
        informed = {pos: t["language"] for (vid, pos), t in roles.items() if vid == v.get("video_id") and t["language"]}
        row = rows.get(v.get("video_id"))
        if not row or row["error"]:
            v["tech"] = None
            continue
        subtitles = tech.describe(json.loads(row["probe_json"]))["subtitles"]
        v["tech"] = {
            **tech.timing_of(row),
            **{k: row[k] for k in ("container", "duration", "bit_rate", "video_codec", "width", "height", "fps",
                                   "resolution", "orientation")},
            "size": row["file_size"],
            "audio": [{**a, "language": informed.get(n, a["language"])}     # what the person entered counts more
                      for n, a in enumerate(tracks.get(row["video_id"], []), 1)],
            "subtitle_languages": sorted({s["language"] or "und" for s in subtitles}),
        }
    return videos


def _values(video: dict, key: str) -> set[str]:
    """Values the video has for a filter (the same rule filters and counts)."""
    info = video.get("tech")
    if key == "kind":
        path = video.get("raw_path") or video.get("video_path")
        return {"audio" if is_audio(path) else "image" if is_image(path) else "video"}
    if key == "folder":
        return {collections.key_of(video.get("folder")) or "."}
    if key == "tag":
        return set(video.get("tags") or [])
    if key == "status":
        return {video["status"]}
    if key == "review":
        return {video.get("review") or "none"}
    if key == "lang":
        return set(video.get("langs") or [])
    if key == "quality":                    # "ok" or the problems; without analysis it goes into none
        q = video.get("quality")
        return set() if not q else set(q["issues"]) or {"ok"}
    if key == "rights":
        return {video.get("rights") or "none"}
    if key == "role":
        return set(video.get("roles") or [])
    if key == "field":                      # only choice and yes/no become filters: "<field>:<value>"
        return {f"{f['id']}:{f['value']}" for f in video.get("fields") or [] if f["type"] in ("choice", "boolean")}
    if not info:
        return set()
    if key in ("audio", "vcodec", "slang") and is_image(video.get("raw_path")):     # do not apply to photos
        return set()
    if key == "resolution":
        out = {info["resolution"]} if info["resolution"] else set()
        return out | ({"vertical"} if info["orientation"] == "vertical" else set())
    if key == "audio":                      # number of tracks: 0, 1 or "2 or more"
        return {str(min(len(info["audio"]), 2))}
    if key == "vcodec":
        return {info["video_codec"]} if info["video_codec"] else set()
    if key == "fpsmode":
        return {info["fps_mode"]} if info.get("fps_mode") else set()
    if key == "acodec":
        return {a["codec"] for a in info["audio"] if a["codec"]}
    if key == "alang":
        return {a["language"] or "und" for a in info["audio"]}
    return set(info["subtitle_languages"])  # slang


def _order(videos: list[dict], sort: str) -> list[dict]:
    field, reverse = sort.lstrip("-"), sort.startswith("-")
    by_name = sorted(videos, key=lambda v: str(v.get("video_name") or "").casefold())
    if field == "name":
        return by_name[::-1] if reverse else by_name

    def value(v):
        info = v.get("tech") or {}
        if field == "created":
            return v.get("created_at") or None
        if field == "resolution":
            return (_RANK[info["resolution"]], info["width"] * info["height"]) if info.get("resolution") else None
        return info.get(field)

    known = sorted((v for v in by_name if value(v) is not None), key=value, reverse=reverse)
    return known + [v for v in by_name if value(v) is None]      # without the data it goes to the end


def _searchable(video: dict) -> str:
    """Where the Library text search looks: video name and custom field values."""
    words = [str(video.get("video_name") or "")]
    words += [str(f["value"]) for f in video.get("fields") or [] if f["type"] != "boolean"]
    return "\n".join(words).casefold()


def query(videos: list[dict], params: dict) -> dict:
    """`videos` has already been through attach_tech. Returns the page and, per filter, how many videos there are in each option."""
    text = str(params.get("q") or "").strip().casefold()
    wanted = {k: str(params.get(k)) for k in FILTERS if params.get(k) not in (None, "")}
    base = [v for v in videos if text in _searchable(v)]
    values = [{k: _values(v, k) for k in FILTERS} for v in base]

    def passes(have: dict, skip: str | None = None) -> bool:
        return all(value in have[key] for key, value in wanted.items() if key != skip)

    facets: dict[str, dict[str, int]] = {}
    for key in FILTERS:                     # each count ignores its own filter, so the option can be switched
        counts: dict[str, int] = {}
        for have in values:
            if passes(have, skip=key):
                for value in have[key]:
                    counts[value] = counts.get(value, 0) + 1
        facets[key] = counts

    sort = params.get("sort") if params.get("sort") in SORTS else "name"
    found = _order([v for v, have in zip(base, values) if passes(have)], sort)
    per_page = max(1, min(_int(params.get("per_page"), PER_PAGE), MAX_PER_PAGE))
    pages = max(1, -(-len(found) // per_page))
    page = max(1, min(_int(params.get("page"), 1), pages))
    return {"items": found[(page - 1) * per_page: page * per_page], "total": len(found), "page": page,
            "pages": pages, "per_page": per_page, "facets": facets,
            "without_tech": sum(1 for v in videos if v.get("video_id") and not v.get("tech"))}


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
