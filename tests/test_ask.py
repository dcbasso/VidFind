"""RAG /api/ask (step 2): validated citations, per-user isolation, SSE. No real Meilisearch/model."""

from __future__ import annotations

import importlib
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))

SNIPS = [
    {"n": 1, "type": "caption", "video_name": "a.mp4", "video_path": "a/a.mp4", "timestamp": "00:01:00", "start": 60, "text": "o gato subiu"},
    {"n": 2, "type": "scene", "video_name": "b.mp4", "video_path": "b/b.mp4", "timestamp": "00:02:00", "start": 120, "text": "cachorro correndo"},
]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.delenv("OLLAMA_CHAT_MODEL", raising=False)
    import shared.db as db_mod
    import shared.ai as ai_mod
    import shared.rag as rag_mod
    import ai_routes, ask_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, ai_routes, ask_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, ask_routes


def _login(client, db_mod, email, role):
    if not db_mod.has_any_user():
        db_mod.create_user(email="root@x.com", name="Root", password="secretpassword", role="admin")
    if email != "root@x.com":
        db_mod.create_user(email=email, name=role, password="secretpassword", role=role)
    r = client.post("/api/auth/login", json={"email": email, "password": "secretpassword"})
    assert r.status_code == 200


def _chunks(*texts):
    return [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=t))]) for t in texts]


def _events(resp):
    out = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        ev, data = block.split("\n", 1)
        out.append((ev.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


def _setup_model(db_mod):
    p = db_mod.create_ai_provider("L", "ollama", "http://ollama:11434")
    return db_mod.add_ai_model(p["id"], "qwen2.5:7b", "Qwen")


def test_validate_citations_drops_invented_numbers():
    from shared import rag
    text, cited = rag.validate_citations("O gato subiu [1] e voou [7] , também [2][1].", SNIPS)
    assert "[7]" not in text
    assert [s["n"] for s in cited] == [1, 2]


def test_validate_citations_none():
    from shared import rag
    text, cited = rag.validate_citations("Não encontrei isso no acervo.", SNIPS)
    assert cited == [] and text == "Não encontrei isso no acervo."


def test_to_snippets_and_messages():
    from shared import rag
    hits = [{"text": "  fala   aqui ", "video_name": "a", "video_path": "p", "timestamp": "t", "start": 1,
             "_federation": {"indexUid": "videos"}},
            {"description": "", "_federation": {"indexUid": "video_scenes"}},
            {"description": "cena", "video_name": "b", "_federation": {"indexUid": "video_scenes"}}]
    sn = rag.to_snippets(hits)
    assert [s["n"] for s in sn] == [1, 2] and sn[0]["text"] == "fala aqui" and sn[1]["type"] == "scene"
    msgs = rag.build_messages("pergunta?", sn, [{"role": "user", "content": "oi"}])
    assert msgs[0]["role"] == "system" and "Question: pergunta?" in msgs[-1]["content"]
    assert "[1] (a @ t, speech) fala aqui" in msgs[-1]["content"]


def test_ask_streams_and_persists(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: SNIPS)
    monkeypatch.setattr(routes.ai, "chat", lambda *a, **k: iter(_chunks("O gato ", "subiu [1] [9]")))
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")
    r = c.post("/api/ask", json={"question": "o que o gato fez?", "model_id": m["id"]})
    assert r.status_code == 200 and r.mimetype == "text/event-stream"
    ev = _events(r)
    assert [e for e, _ in ev][0] == "meta" and ev[0][1]["model"]["kind"] == "local"
    assert "".join(d["text"] for e, d in ev if e == "token") == "O gato subiu [1] [9]"
    done = ev[-1]
    assert done[0] == "done" and "[9]" not in done[1]["answer"]
    assert [s["n"] for s in done[1]["sources"]] == [1]
    conv = c.get(f"/api/ai/conversations/{ev[0][1]['conversation_id']}").get_json()["conversation"]
    assert [x["role"] for x in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["sources"][0]["video_name"] == "a.mp4"


def test_conversations_are_isolated_per_user(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: SNIPS)
    monkeypatch.setattr(routes.ai, "chat", lambda *a, **k: iter(_chunks("ok [1]")))
    a = app_mod.app.test_client()
    _login(a, db_mod, "a@x.com", "editor")
    cid = _events(a.post("/api/ask", json={"question": "q", "model_id": m["id"]}))[0][1]["conversation_id"]
    b = app_mod.app.test_client()
    _login(b, db_mod, "b@x.com", "editor")
    assert b.get(f"/api/ai/conversations/{cid}").status_code == 404
    assert b.delete(f"/api/ai/conversations/{cid}").status_code == 404
    assert b.post("/api/ask", json={"question": "q", "conversation_id": cid}).status_code == 404
    assert b.get("/api/ai/conversations").get_json()["conversations"] == []
    assert len(a.get("/api/ai/conversations").get_json()["conversations"]) == 1
    assert a.delete(f"/api/ai/conversations/{cid}").status_code == 200


def test_ask_rejects_model_not_allowed_for_role(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)
    db_mod.update_ai_model(m["id"], roles=["admin"])
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")
    assert c.post("/api/ask", json={"question": "q", "model_id": m["id"]}).status_code == 400
    assert c.post("/api/ask", json={"question": "q"}).get_json()["error"] == "no_model"
    assert c.post("/api/ask", json={"question": ""}).status_code == 400


def test_ask_search_and_model_errors_become_sse_error(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(routes.rag, "retrieve", boom)
    assert _events(c.post("/api/ask", json={"question": "q"}))[-1] == ("error", {"error": "search_failed"})
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: SNIPS)
    monkeypatch.setattr(routes.ai, "chat", boom)
    assert _events(c.post("/api/ask", json={"question": "q"}))[-1] == ("error", {"error": "model_failed"})


def test_queue_busy_flag_only_for_local(env, monkeypatch):
    app_mod, db_mod, routes = env
    _setup_model(db_mod)
    monkeypatch.setattr(routes, "count_running_jobs", lambda: 1)
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(routes.ai, "chat", lambda *a, **k: iter(_chunks("Não encontrei isso no acervo.")))
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")
    assert _events(c.post("/api/ask", json={"question": "q"}))[0][1]["queue_busy"] is True


# ── retrieval: exact quoted term and noise from short lines ─────────────────

def _fake_meili(monkeypatch, rag_mod, by_query):
    sent = []

    def post(url, headers=None, json=None, timeout=None):
        q = json["queries"][0]["q"]
        hybrid = "hybrid" in json["queries"][0]
        sent.append((q, hybrid))
        hits = by_query.get(q, [])
        return SimpleNamespace(status_code=200, json=lambda: {"hits": hits})
    monkeypatch.setattr(rag_mod.requests, "post", post)
    return sent


def _hit(text, start=1.0, vp="/v/a.mp4"):
    return {"text": text, "video_name": "a", "video_path": vp, "timestamp": "00:00:01", "start": start,
            "_federation": {"indexUid": "videos"}}


def test_quoted_term_is_searched_as_exact_phrase_first(monkeypatch):
    from shared import rag
    sent = _fake_meili(monkeypatch, rag, {'"peraí"': [_hit("Não, peraí.", 73)],
                                          "foi dito alguma vez a palavra \"peraí\"?": [_hit("assunto qualquer longo o bastante")]})
    out = rag.retrieve("http://m", "k", 'foi dito alguma vez a palavra "peraí"?')
    assert sent[0] == ('"peraí"', False)                       # exact phrase, keywords only
    assert out[0]["text"] == "Não, peraí." and out[0]["n"] == 1   # the exact hit comes first, even if short
    assert any(q == "peraí" and h for q, h in sent)            # and the question without stop words


def test_short_semantic_noise_is_dropped_but_exact_hits_kept(monkeypatch):
    from shared import rag
    _fake_meili(monkeypatch, rag, {"qual o diferencial do atendimento": [_hit("Tá."), _hit("Mais focada."),
                                                                          _hit("Respeito pelas suas necessidades e esse investimento.", 5)]})
    out = rag.retrieve("http://m", "k", "qual o diferencial do atendimento")
    assert [x["text"] for x in out] == ["Respeito pelas suas necessidades e esse investimento."]


def test_short_hit_with_a_question_word_survives_without_quotes(monkeypatch):
    from shared import rag
    _fake_meili(monkeypatch, rag, {"peraí": [_hit("Não, peraí.", 73), _hit("Tá.", 80)],
                                   "foi dito peraí nos vídeos?": [_hit("Mais focada.", 90)]})
    out = rag.retrieve("http://m", "k", "foi dito peraí nos vídeos?")
    assert [x["text"] for x in out] == ["Não, peraí."]          # "Tá." and "Mais focada." are noise


def test_content_query_and_quotes():
    from shared import rag
    assert rag.content_query("foi dito alguma vez a palavra peraí nos vídeos?") == "peraí"
    assert rag.quoted_terms("alguém falou 'peraí' ou “ok então”?") == ["peraí", "ok então"]
    assert rag.quoted_terms("it's fine, don't worry") == []


# ── the answer does not depend on the connection (the bubble follows screen changes) ────

def test_answer_is_saved_and_can_be_followed_after_leaving(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)
    release = threading.Event()

    def slow(*a, **k):
        yield _chunks("primeira ")[0]
        release.wait(10)
        yield _chunks("segunda")[0]
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: [])
    monkeypatch.setattr(routes.ai, "chat", slow)
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")
    r = c.post("/api/ask", json={"question": "q", "model_id": m["id"]}, buffered=False)
    next(iter(r.response))
    r.close()                                             # the person changed screens
    cid = c.get("/api/ai/conversations").get_json()["conversations"][0]["id"]
    conv = c.get(f"/api/ai/conversations/{cid}").get_json()["conversation"]
    assert conv["running"] is True and [x["role"] for x in conv["messages"]] == ["user"]
    assert c.post("/api/ask", json={"question": "outra", "conversation_id": cid}).status_code == 409
    other = app_mod.app.test_client()
    _login(other, db_mod, "b@x.com", "editor")
    assert other.get(f"/api/ai/conversations/{cid}/stream").status_code == 404
    release.set()
    ev = _events(c.get(f"/api/ai/conversations/{cid}/stream"))      # reattached: sees it from the beginning
    assert [e for e, _ in ev] == ["meta", "sources", "token", "token", "done"]
    conv = c.get(f"/api/ai/conversations/{cid}").get_json()["conversation"]
    assert conv["running"] is False and conv["messages"][-1]["content"] == "primeira segunda"


def test_agent_falls_back_to_search_when_model_has_no_tools(env, monkeypatch):
    app_mod, db_mod, routes = env
    m = _setup_model(db_mod)

    def chat(provider, model, messages, **kw):
        if not kw.get("stream"):
            raise RuntimeError("does not support tools")
        return iter(_chunks("ok [1]"))
    monkeypatch.setattr(routes.rag, "retrieve", lambda *a, **k: SNIPS)
    monkeypatch.setattr(routes.ai, "chat", chat)
    c = app_mod.app.test_client()
    _login(c, db_mod, "ed@x.com", "editor")
    ev = _events(c.post("/api/ask", json={"question": "q", "model_id": m["id"], "agent": True}))
    assert ev[-1][0] == "done" and ev[-1][1]["answer"] == "ok [1]"
    conv = c.get(f"/api/ai/conversations/{ev[0][1]['conversation_id']}").get_json()["conversation"]
    assert [x["role"] for x in conv["messages"]] == ["user", "assistant"]


def test_subtitle_as_webvtt_for_the_player(env, monkeypatch):
    """Subtitle on the video (WCAG 1.2.2): same content as the SRT, without becoming markup in the VTT."""
    web, db_mod, _ = env
    monkeypatch.setattr(web, "_fetch_segments", lambda path, lang=None: [
        {"start": 1.5, "end": 4, "text": "a <b>\n\n& c"}])
    client = web.app.test_client()
    _login(client, db_mod, "root@x.com", "admin")
    r = client.get("/api/subtitle?video_path=x.mp4&format=vtt")
    assert r.mimetype == "text/vtt" and "Content-Disposition" not in r.headers
    assert r.get_data(as_text=True) == "WEBVTT\n\n00:00:01.500 --> 00:00:04.000\na &lt;b&gt; &amp; c\n"
    assert client.get("/api/subtitle?video_path=x.mp4").headers["Content-Disposition"].startswith("attachment")


@pytest.mark.parametrize("question, lang", [
    ("how many videos I have on my env?", "en"), ("how many items are in the archive?", "en"),
    ("quantos itens tem no acervo?", "pt"), ("quantos vídeos eu tenho?", "pt"),
    ("¿cuántos videos tengo?", "es"), ("cuantos elementos hay en el archivo", "es"),
    ("o que falam sobre preço?", "pt"), ('who said "bom dia"?', "en"),
    ("iPhone 15", None), ("2024", None), ("combien de vidéos ai-je ?", None),
])
def test_language_of_the_question(question, lang):
    from shared import rag
    assert rag.detect_language(question) == lang


def test_language_rule_names_the_language_or_falls_back():
    from shared import rag
    assert rag.language_rule("pt", "how many videos?").startswith("Answer in English")
    assert "answer in Spanish" in rag.language_rule("es", "iPhone 15")
