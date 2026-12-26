"""Acervo: filtros pela ficha técnica, contagens por opção, ordenação e páginas."""
from __future__ import annotations

from shared import library, tech
from test_recipes import _client, env  # noqa: F401


def _probe(width, height, audios, vcodec="h264", duration=10, subtitle=None):
    streams = [{"codec_type": "video", "codec_name": vcodec, "width": width, "height": height, "avg_frame_rate": "25/1"}]
    streams += [{"codec_type": "audio", "codec_name": c, "channels": 2, "tags": {"language": lang}} for c, lang in audios]
    if subtitle:
        streams.append({"codec_type": "subtitle", "codec_name": "mov_text", "tags": {"language": subtitle}})
    return {"streams": streams, "format": {"duration": str(duration), "format_name": "mp4"}}


def _video(db, tmp_path, name, probe, folder="RAW"):
    video = db.upsert_video(raw_path=str(tmp_path / f"{name}.mp4"), folder=folder, name=name)
    if probe:
        tech.save(video["id"], str(tmp_path / f"{name}.mp4"), 1000, 1.0, probe)
    return video


def _seed(db, tmp_path):
    _video(db, tmp_path, "alfa", _probe(1920, 1080, [("ac3", "por"), ("aac", "eng")], duration=90, subtitle="por"))
    _video(db, tmp_path, "beta", _probe(1080, 1920, [("aac", "und")], duration=30), folder="RAW/Shows")
    _video(db, tmp_path, "gama", _probe(3840, 2160, [], vcodec="hevc", duration=60))
    _video(db, tmp_path, "delta", None)


def test_filters_counts_and_pages(env, tmp_path):
    web, db, _ = env
    _seed(db, tmp_path)
    ana = _client(web, "ana@x.com")
    get = lambda **kw: ana.get("/api/library", query_string=kw).get_json()
    names = lambda **kw: [v["video_name"] for v in get(**kw)["items"]]

    everything = get()
    assert [v["video_name"] for v in everything["items"]] == ["alfa", "beta", "delta", "gama"]
    assert everything["without_tech"] == 1 and "raw_path" not in everything["items"][0]
    assert names(audio="2") == ["alfa"] and names(audio="0") == ["gama"]
    assert names(resolution="vertical") == ["beta"] and names(resolution="fhd") == ["alfa", "beta"]
    assert names(vcodec="hevc") == ["gama"] and names(acodec="aac") == ["alfa", "beta"]
    assert names(alang="eng") == ["alfa"] and names(alang="und") == ["beta"] and names(slang="por") == ["alfa"]
    assert names(folder="Shows") == ["beta"] and names(q="ELT") == ["delta"]
    assert names(sort="-duration") == ["alfa", "gama", "beta", "delta"]
    assert names(sort="duration")[-1] == "delta"

    # a contagem de um filtro respeita os outros, mas não a própria escolha
    fhd = get(resolution="fhd")["facets"]
    assert fhd["resolution"] == {"fhd": 2, "4k": 1, "vertical": 1} and fhd["audio"] == {"2": 1, "1": 1}

    page = get(per_page="2", page="9")
    assert (page["total"], page["pages"], page["page"], len(page["items"])) == (4, 2, 2, 2)
    assert web.app.test_client().get("/api/library").status_code == 401


def test_status_and_content_language():
    items = [{"video_name": "a", "status": library.status_of("running"), "langs": ["pt-BR"], "tech": None},
             {"video_name": "b", "status": library.status_of("canceled"), "langs": ["en"], "tech": None},
             {"video_name": "c", "status": library.status_of(None), "langs": [], "tech": None}]
    by = lambda **kw: [v["video_name"] for v in library.query(items, kw)["items"]]
    assert by(status="processing") == ["a"] and by(status="failed") == ["b"] and by(status="ready") == ["c"]
    assert by(lang="en") == ["b"] and by(tag="x") == []
