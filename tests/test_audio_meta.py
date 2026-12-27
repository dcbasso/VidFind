"""Metadados embutidos, função das faixas, direitos e filtros."""
from __future__ import annotations

import struct
from datetime import date, timedelta

from shared import audio_meta, library
from test_audio_tracks import media  # noqa: F401
from test_recipes import env  # noqa: F401


def test_reads_ixml_and_refuses_entities(tmp_path):
    def wav(xml: bytes):
        chunk = b"iXML" + struct.pack("<I", len(xml)) + xml + b"\0" * (len(xml) & 1)
        (tmp_path / "f.wav").write_bytes(b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WAVE" + chunk)
        return audio_meta.read_ixml(str(tmp_path / "f.wav"))

    assert wav(b"<BWFXML><SCENE>12</SCENE><TRACK_LIST><TRACK><NAME>Boom</NAME></TRACK></TRACK_LIST></BWFXML>") == {
        "scene": "12", "tracks": ["Boom"]}
    assert wav(b'<!DOCTYPE x [<!ENTITY a "b">]><BWFXML><SCENE>&a;</SCENE></BWFXML>') == {}
    assert wav(b"<quebrado") == {}


def test_roles_rights_usage_and_filters(media):
    ana, db, film, voice = media
    r = ana.put("/api/audio/tracks", json={"video_path": film, "tracks": [{"position": 1, "role": "music", "language": "spa"}]})
    assert r.status_code == 200
    assert ana.put("/api/audio/tracks", json={"video_path": film, "tracks": [{"position": 1, "role": "x"}]}).status_code == 400

    soon = (date.today() + timedelta(days=10)).isoformat()
    r = ana.put("/api/video/rights", json={"video_path": voice, "rights": {"isrc": "br-abc-26-00001", "valid_until": soon}})
    assert r.get_json()["rights"]["isrc"] == "BRABC2600001" and r.get_json()["rights"]["state"] == "expiring"
    for bad in ({"isrc": "123"}, {"valid_until": "31/12/2026"}):
        assert ana.put("/api/video/rights", json={"video_path": voice, "rights": bad}).status_code == 400

    assert ana.post("/api/audio/track", json={"video_path": film, "audio_path": voice, "mode": "add"}).status_code == 201
    info = ana.get("/api/audio/info", query_string={"video_path": voice}).get_json()
    assert [u["name"] for u in info["rights"]["used_in"]] == ["filme nova faixa"]

    items = library.attach_tech([{"video_id": db.get_video_by_path(p)["id"], "video_name": p, "video_path": p,
                                  "raw_path": p, "folder": "RAW"} for p in (film, voice)])
    assert [v["video_path"] for v in library.query(items, {"rights": "expiring"})["items"]] == [voice]
    assert [v["video_path"] for v in library.query(items, {"role": "music"})["items"]] == [film]
    assert [v["video_path"] for v in library.query(items, {"alang": "spa"})["items"]] == [film]
