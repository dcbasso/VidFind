"""Images in the archive: checked upload, technical data, camera data, filters and what does not apply."""
from __future__ import annotations

import io

import pytest

from shared import images, library
from test_recipes import _client, env  # noqa: F401

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


def _jpeg(size=(400, 200)) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6                                   # stored lying down: shown upright
    exif[0x0110] = "Camera X"
    exif.get_ifd(0x8825).update({1: "S", 2: (23.0, 30.0, 0.0), 3: "W", 4: (46.0, 36.0, 0.0)})
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, "JPEG", exif=exif)
    return out.getvalue()


def _send(client, name: str, data: bytes):
    r = client.post("/api/uploads/init", json={"filename": name, "total_size": len(data)})
    upload = r.get_json()["upload"]["id"]
    client.patch(f"/api/uploads/{upload}/chunk?index=0", data=data)
    return client.post(f"/api/uploads/{upload}/complete")


@pytest.fixture
def ana(env, tmp_path, monkeypatch):
    web, db, _ = env
    monkeypatch.setattr(web, "VIDEOS_PATH", str(tmp_path))
    return _client(web, "ana@x.com"), db


def test_upload_info_thumbnail_and_filters(ana):
    client, db = ana
    r = _send(client, "foto.jpg", _jpeg())
    assert r.status_code == 200
    path = r.get_json()["video"]["play_path"]

    info = client.get("/api/image/info", query_string={"video_path": path}).get_json()["image"]
    assert (info["width"], info["height"], info["format"]) == (200, 400, "JPEG")
    assert info["exif"]["model"] == "Camera X" and info["gps"] == {"lat": -23.5, "lon": -46.6}

    thumb = client.get("/api/video/thumbnail", query_string={"video_path": path})
    assert thumb.status_code == 200 and Image.open(io.BytesIO(thumb.data)).size[0] < Image.open(io.BytesIO(thumb.data)).size[1]
    assert client.get("/api/video", query_string={"path": path}).mimetype == "image/jpeg"
    assert client.get("/video", query_string={"path": path}).headers["Location"].startswith("/image?path=")

    items = library.attach_tech(library.listing("http://127.0.0.1:1", {}))
    found = library.query(items, {"kind": "image", "resolution": "vertical"})
    assert [v["video_name"] for v in found["items"]] == ["foto"] and found["facets"]["audio"] == {}
    assert found["items"][0]["status"] == "ready" and library.query(items, {"kind": "video"})["total"] == 0

    made = client.post("/api/jobs", json={"video_path": path})
    assert made.status_code >= 400 or made.get_json()["job"]["steps"] == []


def test_refuses_what_is_not_the_image_it_claims(ana, tmp_path):
    client, db = ana
    for name, data in (("falsa.jpg", b"<svg onload=alert(1)>"), ("troca.png", _jpeg())):
        r = _send(client, name, data)
        assert r.status_code == 400 and r.get_json()["error"] == "image_invalid"
    assert not list((tmp_path / "RAW").iterdir()) and not db.list_catalog_videos()
    with pytest.raises(images.ImageError):
        images.probe(tmp_path / "nada.gif")


def test_same_name_does_not_share_files(ana, tmp_path):
    client, _ = ana
    (tmp_path / "RAW").mkdir(exist_ok=True)
    (tmp_path / "RAW" / "foto.mp4").write_bytes(b"x")
    path = _send(client, "foto.jpg", _jpeg()).get_json()["video"]["play_path"]
    assert path.rsplit("/", 1)[1] != "foto.jpg"


def test_delete_removes_the_file(ana, tmp_path, monkeypatch):
    client, db = ana
    import delete_routes
    monkeypatch.setattr(delete_routes, "VIDEOS_PATH", str(tmp_path))
    monkeypatch.setattr(delete_routes, "SRT_PATH", str(tmp_path / "srt"))
    monkeypatch.setattr(delete_routes, "_clear_index", lambda paths: None)
    path = _send(client, "foto.jpg", _jpeg()).get_json()["video"]["play_path"]
    assert client.delete("/api/video", query_string={"video_path": path}).status_code == 200
    assert not (tmp_path / "RAW" / "foto.jpg").exists() and not db.list_catalog_videos()


@pytest.mark.parametrize("ext,fmt", [("jpg", "JPEG"), ("png", "PNG"), ("webp", "WEBP"), ("gif", "GIF"), ("jpg", "MPO")])
def test_every_accepted_format(ana, ext, fmt):
    client, _ = ana
    out = io.BytesIO()
    first = Image.new("RGB", (30, 20), "blue")
    if fmt == "MPO":
        first.save(out, fmt, save_all=True, append_images=[Image.new("RGB", (30, 20), "red")])
    else:
        first.save(out, fmt)
    assert _send(client, f"foto-{fmt.lower()}.{ext}", out.getvalue()).status_code == 200
