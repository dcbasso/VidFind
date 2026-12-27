# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Media metadata: what comes embedded in the file (ID3, BWF, iXML), the role of each audio track
and the rights (author, ISRC, license, expiry, usage). The file is never rewritten."""

from __future__ import annotations

import json
import re
import struct
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from shared.db import get_db, utc_now

ROLES = ("dialogue", "music", "effects", "narration", "description", "mix", "other")
RIGHTS = ("author", "holder", "isrc", "license", "valid_until", "usage_notes")
STATES = ("expired", "expiring", "valid", "none")
EXPIRING_DAYS = 30
MAX_TEXT, MAX_NOTES, MAX_IXML = 200, 2000, 1_000_000
_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")
_IXML = ("PROJECT", "SCENE", "TAKE", "TAPE", "NOTE", "UBITS", "CIRCLED", "FILE_UID")


class MetaError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def read_ixml(path: str) -> dict:
    """iXML block of a WAV/BWF (field recorders), which ffprobe does not read."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
                return {}
            while len(chunk := f.read(8)) == 8:
                name, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
                if name == b"iXML":
                    if size > MAX_IXML:
                        return {}
                    raw = f.read(size).rstrip(b"\0")
                    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:      # no entities
                        return {}
                    root = ET.fromstring(raw)
                    out = {k.lower(): (root.findtext(k) or "").strip()[:MAX_TEXT] for k in _IXML}
                    out["tracks"] = [(t.findtext("NAME") or "").strip()[:MAX_TEXT] for t in root.iter("TRACK")][:64]
                    return {k: v for k, v in out.items() if v}
                if size == 0xFFFFFFFF:          # data of an RF64: the real size is in another block
                    return {}
                f.seek(size + (size & 1), 1)
    except (OSError, ET.ParseError, struct.error):
        pass
    return {}


def embedded_tags(video_id: int, db_path: str | None = None) -> dict[str, str]:
    """Container tags (ID3, Vorbis, BWF bext…) read by the technical data."""
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT probe_json FROM video_tech WHERE video_id = ?", (video_id,)).fetchone()
    finally:
        conn.close()
    if not row or not row["probe_json"]:
        return {}
    tags = (json.loads(row["probe_json"]).get("format") or {}).get("tags") or {}
    skip = {"major_brand", "minor_version", "compatible_brands"}
    return {str(k): str(v)[:MAX_NOTES] for k, v in list(tags.items())[:60] if k.lower() not in skip}


def tracks(video_id: int, db_path: str | None = None) -> dict[int, dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM audio_track_info WHERE video_id = ?", (video_id,)).fetchall()
    finally:
        conn.close()
    return {r["position"]: {"role": r["role"], "language": r["language"], "note": r["note"]} for r in rows}


def all_tracks(db_path: str | None = None) -> dict[tuple[int, int], dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM audio_track_info").fetchall()
    finally:
        conn.close()
    return {(r["video_id"], r["position"]): {"role": r["role"], "language": r["language"]} for r in rows}


def save_tracks(video_id: int, items, db_path: str | None = None) -> None:
    if not isinstance(items, list) or len(items) > 64:
        raise MetaError("param_invalid")
    rows = []
    for item in items:
        if not isinstance(item, dict) or type(item.get("position")) is not int or not 1 <= item["position"] <= 64:
            raise MetaError("param_invalid")
        role = str(item.get("role") or "")
        language = str(item.get("language") or "").strip().lower()
        if role and role not in ROLES:
            raise MetaError("role_invalid")
        if language and not re.fullmatch(r"[a-z]{3}", language):
            raise MetaError("language_invalid")
        rows.append((video_id, item["position"], role, language, str(item.get("note") or "").strip()[:MAX_TEXT]))
    conn = get_db(db_path)
    try:
        for row in rows:
            conn.execute("DELETE FROM audio_track_info WHERE video_id = ? AND position = ?", row[:2])
            if any(row[2:]):
                conn.execute("INSERT INTO audio_track_info (video_id, position, role, language, note) "
                             "VALUES (?, ?, ?, ?, ?)", row)
    finally:
        conn.close()


def state_of(rights: dict | None, today: date | None = None) -> str:
    """`none` with nothing about licensing; otherwise expired, expiring within 30 days or current."""
    if not rights or not (rights.get("license") or rights.get("valid_until")):
        return "none"
    until = rights.get("valid_until")
    if not until:
        return "valid"
    today = today or date.today()
    end = date.fromisoformat(until)
    return "expired" if end < today else "expiring" if end <= today + timedelta(days=EXPIRING_DAYS) else "valid"


def rights(video_id: int, db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM media_rights WHERE video_id = ?", (video_id,)).fetchone()
        used = conn.execute("SELECT v.name, v.play_path AS video_path FROM audio_uses u JOIN videos v ON v.id = u.video_id "
                            "WHERE u.audio_id = ? ORDER BY v.id", (video_id,)).fetchall()
    finally:
        conn.close()
    data = {k: (row[k] if row else "") for k in RIGHTS}
    return {**data, "state": state_of(data), "used_in": [dict(r) for r in used]}


def save_rights(video_id: int, values, user_id: int | None, db_path: str | None = None) -> None:
    if not isinstance(values, dict):
        raise MetaError("param_invalid")
    data = {k: str(values.get(k) or "").strip()[: MAX_NOTES if k == "usage_notes" else MAX_TEXT] for k in RIGHTS}
    data["isrc"] = data["isrc"].replace("-", "").replace(" ", "").upper()
    if data["isrc"] and not _ISRC.match(data["isrc"]):
        raise MetaError("isrc_invalid")
    if data["valid_until"]:
        try:
            data["valid_until"] = date.fromisoformat(data["valid_until"]).isoformat()
        except ValueError:
            raise MetaError("date_invalid") from None
    conn = get_db(db_path)
    try:
        conn.execute("DELETE FROM media_rights WHERE video_id = ?", (video_id,))
        if any(data.values()):
            conn.execute(f"INSERT INTO media_rights (video_id, {', '.join(RIGHTS)}, updated_by, updated_at) "
                         f"VALUES (?, {', '.join('?' * len(RIGHTS))}, ?, ?)",
                         (video_id, *[data[k] for k in RIGHTS], user_id, utc_now()))
    finally:
        conn.close()


def rights_by_video(db_path: str | None = None) -> dict[int, str]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT video_id, license, valid_until FROM media_rights").fetchall()
    finally:
        conn.close()
    return {r["video_id"]: state_of(dict(r)) for r in rows}


def record_use(audio_id: int, video_id: int, db_path: str | None = None) -> None:
    """This audio went into a track of that video."""
    conn = get_db(db_path)
    try:
        conn.execute("INSERT OR IGNORE INTO audio_uses (audio_id, video_id) VALUES (?, ?)", (audio_id, video_id))
    finally:
        conn.close()
