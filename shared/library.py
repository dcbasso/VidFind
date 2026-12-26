# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Acervo: junta a ficha técnica aos vídeos do catálogo, filtra, ordena e pagina.

Recebe a lista já montada (catálogo + busca) para valer também para vídeos antigos que só existem no índice.
O filtro fica aqui, e não na rota, para o assistente responder com o mesmo resultado que a tela."""

from __future__ import annotations

import json

from shared import collections_registry as collections
from shared import tech
from shared.db import get_db

PER_PAGE, MAX_PER_PAGE = 48, 200
FILTERS = ("folder", "tag", "resolution", "audio", "vcodec", "acodec", "alang", "slang", "lang", "status")
SORTS = ("name", "-name", "-created", "created", "-duration", "duration", "-size", "size", "-resolution", "resolution")
_RANK = {"4k": 4, "fhd": 3, "hd": 2, "sd": 1}


def status_of(job_status: str | None) -> str:
    if job_status in ("queued", "running", "paused", "canceling"):
        return "processing"
    return "failed" if job_status in ("failed", "canceled") else "ready"


def attach_tech(videos: list[dict], db_path: str | None = None) -> list[dict]:
    """Acrescenta `tech` (ou None, se ainda não foi lida) e `status` a cada vídeo."""
    conn = get_db(db_path)
    try:
        rows = {r["video_id"]: r for r in conn.execute("SELECT * FROM video_tech")}
        tracks: dict[int, list[dict]] = {}
        for r in conn.execute("SELECT * FROM video_audio_tracks ORDER BY video_id, position"):
            tracks.setdefault(r["video_id"], []).append(
                {k: r[k] for k in ("codec", "channels", "channel_layout", "language")})
    finally:
        conn.close()
    for v in videos:
        v["status"] = status_of(v.get("job_status"))
        row = rows.get(v.get("video_id"))
        if not row or row["error"]:
            v["tech"] = None
            continue
        subtitles = tech.describe(json.loads(row["probe_json"]))["subtitles"]
        v["tech"] = {
            **{k: row[k] for k in ("container", "duration", "bit_rate", "video_codec", "width", "height", "fps",
                                   "resolution", "orientation")},
            "size": row["file_size"],
            "audio": tracks.get(row["video_id"], []),
            "subtitle_languages": sorted({s["language"] or "und" for s in subtitles}),
        }
    return videos


def _values(video: dict, key: str) -> set[str]:
    """Valores que o vídeo tem para um filtro (a mesma regra filtra e conta)."""
    info = video.get("tech")
    if key == "folder":
        return {collections.key_of(video.get("folder")) or "."}
    if key == "tag":
        return set(video.get("tags") or [])
    if key == "status":
        return {video["status"]}
    if key == "lang":
        return set(video.get("langs") or [])
    if not info:
        return set()
    if key == "resolution":
        out = {info["resolution"]} if info["resolution"] else set()
        return out | ({"vertical"} if info["orientation"] == "vertical" else set())
    if key == "audio":                      # quantidade de faixas: 0, 1 ou "2 ou mais"
        return {str(min(len(info["audio"]), 2))}
    if key == "vcodec":
        return {info["video_codec"]} if info["video_codec"] else set()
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
    return known + [v for v in by_name if value(v) is None]      # sem o dado vai para o fim


def query(videos: list[dict], params: dict) -> dict:
    """`videos` já passou por attach_tech. Devolve a página e, por filtro, quantos vídeos há em cada opção."""
    text = str(params.get("q") or "").strip().casefold()
    wanted = {k: str(params.get(k)) for k in FILTERS if params.get(k) not in (None, "")}
    base = [v for v in videos if text in str(v.get("video_name") or "").casefold()]
    values = [{k: _values(v, k) for k in FILTERS} for v in base]

    def passes(have: dict, skip: str | None = None) -> bool:
        return all(value in have[key] for key, value in wanted.items() if key != skip)

    facets: dict[str, dict[str, int]] = {}
    for key in FILTERS:                     # cada contagem ignora o próprio filtro, para poder trocar de opção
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
