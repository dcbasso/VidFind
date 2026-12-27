"""Semantic/hybrid search: parameters, fallback, federation and indexer helpers.

No external services: Meilisearch is simulated with monkeypatch on requests.post.
"""

from __future__ import annotations

import sys
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))
sys.path.insert(0, str(REPO_ROOT / "indexer"))


class FakeResponse:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data
        self.text = str(data)

    def json(self):
        return self._data


@pytest.fixture()
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("SECRET_KEY", "test")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    import shared.db as db_mod
    import app as web_app

    importlib.reload(db_mod)
    importlib.reload(web_app)
    return web_app


def _unwrap(fn):
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    return fn


def _call(web, view, url, **params):
    with web.app.test_request_context(url, query_string=params):
        return _unwrap(getattr(web, view))().get_json()


def _capture(monkeypatch, web, responder):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "json": json})
        return responder(json)

    monkeypatch.setattr(web.requests, "post", fake_post)
    return calls


def test_hybrid_query_shape_and_filters(web, monkeypatch):
    calls = _capture(monkeypatch, web, lambda p: FakeResponse(200, {"hits": [], "estimatedTotalHits": 0}))
    r = _call(web, "search_all", "/api/search/all", q="dinheiro", folder="a/b", lang="pt-BR")

    assert r["mode"] == "hybrid" and r["mode_reason"] is None
    payload = calls[0]["json"]
    assert calls[0]["url"].endswith("/multi-search")
    assert "federation" in payload
    assert [q["indexUid"] for q in payload["queries"]] == [web.INDEX_NAME, web.SCENES_INDEX]
    for q in payload["queries"]:
        assert q["hybrid"] == {"embedder": "default", "semanticRatio": 0.5}
        assert q["rankingScoreThreshold"] == web.SEMANTIC_MIN_SCORE
        assert q["filter"] == 'folder IN ["a/b", "RAW/a/b", "4k/a/b", "1080p/a/b", "720p/a/b", "CONVERTED/a/b"] AND lang = "pt-BR"'


@pytest.mark.parametrize("mode,ratio", [("semantic", 1.0), ("keyword", None), ("bogus", 0.5)])
def test_modes(web, monkeypatch, mode, ratio):
    calls = _capture(monkeypatch, web, lambda p: FakeResponse(200, {"results": [{"hits": []}]}))
    _call(web, "search", "/api/search", q="orçamento", mode=mode)
    q = calls[0]["json"]["queries"][0]
    if ratio is None:
        assert "hybrid" not in q and "rankingScoreThreshold" not in q
    else:
        assert q["hybrid"]["semanticRatio"] == ratio


def test_short_query_skips_semantic(web, monkeypatch):
    calls = _capture(monkeypatch, web, lambda p: FakeResponse(200, {"results": [{"hits": []}]}))
    r = _call(web, "search", "/api/search", q="Sol")
    assert r["mode"] == "keyword" and r["mode_reason"] == "short_query"
    assert "hybrid" not in calls[0]["json"]["queries"][0]


def test_fallback_to_keyword_when_embedder_missing(web, monkeypatch):
    def responder(payload):
        if any("hybrid" in q for q in payload["queries"]):
            return FakeResponse(400, {"code": "invalid_search_embedder"})
        return FakeResponse(200, {"results": [{"hits": [{"text": "oi"}], "estimatedTotalHits": 1}]})

    calls = _capture(monkeypatch, web, responder)
    r = _call(web, "search", "/api/search", q="orçamento")
    assert r["mode"] == "keyword" and r["mode_reason"] == "embedder_unavailable"
    assert len(r["hits"]) == 1 and len(calls) == 2


def test_federated_hits_are_typed(web, monkeypatch):
    hits = [
        {"text": "grana", "_formatted": {"text": "<mark>grana</mark>"}, "_rankingScore": 0.8,
         "_federation": {"indexUid": "videos"}, "lang": "pt-BR"},
        {"description": "praia", "_rankingScore": 0.7, "_federation": {"indexUid": "video_scenes"}},
    ]
    _capture(monkeypatch, web, lambda p: FakeResponse(200, {"hits": hits, "estimatedTotalHits": 2}))
    r = _call(web, "search_all", "/api/search/all", q="dinheiro")
    assert [(h["type"], h["text"], h["score"]) for h in r["hits"]] == [
        ("caption", "<mark>grana</mark>", 0.8),
        ("scene", "praia", 0.7),
    ]


def test_languages_merges_facets(web, monkeypatch):
    facets = iter([{"pt-BR": 38, "en": 13}, {"pt-BR": 23, "es": 5}])
    _capture(monkeypatch, web, lambda p: FakeResponse(200, {"facetDistribution": {"lang": next(facets)}}))
    r = _call(web, "languages", "/api/languages")
    assert r[0] == {"code": "pt-BR", "label": "Português (Brasil)", "count": 61}
    assert {l["code"] for l in r} == {"pt-BR", "en", "es"}


# ── indexer helpers ──────────────────────────────────────────────────────────

@pytest.fixture()
def indexer(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    import indexer as idx

    return importlib.reload(idx)


def test_build_context_expands_short_segments(indexer):
    texts = ["O estúdio busca tratar com respeito todo o processo", "com o nosso cliente,", "clientes.",
             "Bom dia a todos, sejam bem-vindos ao estúdio"]
    ctx = indexer.build_context(texts, 2)
    assert "clientes." in ctx and "nosso cliente" in ctx and len(ctx) > len(texts[2])
    long = ["x" * 300, "y" * 300]
    assert indexer.build_context(long, 0) == long[0]  # already long: no neighbors


@pytest.mark.parametrize("text,expected", [
    ("I'm sorry, I cannot assist with this request.", True),
    ("Lo siento, no puedo ayudar con esta solicitud.", True),
    ("Desculpe, não posso fornecer ajuda com essa solicitação.", True),
    ("I'm unable to describe this image.", True),
    ("Na imagem, há uma mulher sentada em uma sala moderna.", False),
    ("Sinto muito pela demora, disse ele", False),
    ("Lamento, mas hoje não posso ir", False),
    ("", False),
])
def test_is_refusal(indexer, text, expected):
    assert indexer.is_refusal(text) is expected


def test_embedder_settings(indexer):
    cfg = indexer._embedder_settings("{{doc.text}}")["default"]
    assert cfg["source"] == "ollama"
    assert cfg["url"].endswith("/api/embed")
    assert cfg["model"] == indexer.OLLAMA_EMBED_MODEL
