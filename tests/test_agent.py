"""Read agent (step 5): tools, loop, citations and route. No real Meilisearch/model."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "web"))


def _resp(content="", calls=()):
    tcs = [SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=n, arguments=a)) for i, (n, a) in enumerate(calls)]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tcs or None))])


SNIP = {"n": 1, "type": "caption", "video_name": "a", "video_path": "/a.mp4", "timestamp": "00:01", "start": 60, "text": "o gato"}


def test_agent_loop_calls_tool_then_answers(monkeypatch):
    from shared import agent
    monkeypatch.setattr(agent.rag, "retrieve", lambda *a, **k: [dict(SNIP)])
    seen = []
    script = iter([_resp(calls=[("search_archive", '{"query": "gato"}')]), _resp("O gato aparece [1] e [9].")])

    def chat_fn(messages, tools):
        seen.append((len(messages), tools is not None))
        return next(script)
    ctx = agent.Context("u", "k")
    ev = list(agent.run_agent(chat_fn, ctx, [], "tem gato?"))
    assert [e[0] for e in ev] == ["tool", "final"] and ev[0][1] == {"name": "search_archive", "args": {"query": "gato"}}
    assert seen == [(2, True), (4, True)]        # the 2nd call already brings assistant(tool_calls) + tool
    from shared import rag
    text, cited = rag.validate_citations(ev[1][1], ctx.pool)
    assert "[9]" not in text and [c["n"] for c in cited] == [1]


def test_unknown_tool_and_bad_args_are_refused():
    from shared import agent
    ctx = agent.Context("u", "k")
    assert "unknown tool" in agent.run_tool(ctx, "delete_video", {"path": "x"})
    assert agent.run_tool(ctx, "search_archive", {}) == "error: empty query"
    assert agent._parse_args("não é json") == {} and agent._parse_args('["x"]') == {}
    assert {t["function"]["name"] for t in agent.TOOLS} == {"search_archive", "list_videos", "get_transcript"}


def test_pool_numbers_are_global_and_deduped():
    from shared import agent
    ctx = agent.Context("u", "k")
    a = ctx.add([dict(SNIP, n=1)])
    b = ctx.add([dict(SNIP, n=1), dict(SNIP, n=1, start=99, text="outro")])
    assert a[0]["n"] == 1 and [x["n"] for x in b] == [1, 2] and len(ctx.pool) == 2


def test_max_steps_forces_final_answer(monkeypatch):
    from shared import agent
    calls = []

    def chat_fn(messages, tools):
        calls.append(tools is not None)
        return _resp(calls=[("list_videos", "{}")]) if tools else _resp("resposta forçada")
    monkeypatch.setattr(agent, "run_tool", lambda *a, **k: "x")
    ev = list(agent.run_agent(chat_fn, agent.Context("u", "k"), [], "q", max_steps=2))
    assert ev[-1] == ("final", "resposta forçada") and calls == [True, True, False]


def test_transcript_tool_filters_range(monkeypatch):
    from shared import agent
    monkeypatch.setattr(agent.rag, "fetch_transcript", lambda *a: [
        {"start": 5, "text": "um"}, {"start": 50, "text": "dois"}, {"start": 500, "text": "tres"}])
    out = agent._tool_transcript(agent.Context("u", "k"), {"video_path": "/a.mp4", "from_s": 10, "to_s": 100})
    assert out == "[00:50] dois"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("VIDEOS_PATH", str(tmp_path))
    monkeypatch.setenv("SRT_PATH", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    for k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "OLLAMA_URL", "OLLAMA_CHAT_MODEL"):
        monkeypatch.delenv(k, raising=False)
    import shared.db as db_mod, shared.ai as ai_mod, shared.rag as rag_mod, shared.skills as sk_mod, shared.agent as ag_mod
    import ai_routes, ask_routes, skill_routes
    import app as web_app_mod
    for m in (db_mod, ai_mod, rag_mod, sk_mod, ag_mod, ai_routes, ask_routes, skill_routes, web_app_mod):
        importlib.reload(m)
    web_app_mod.app.config["TESTING"] = True
    return web_app_mod, db_mod, ask_routes


def test_route_agent_mode_emits_tool_events(env, monkeypatch):
    app_mod, db_mod, routes = env
    p = db_mod.create_ai_provider("L", "ollama", "http://x:1")
    db_mod.add_ai_model(p["id"], "m")
    monkeypatch.setattr(routes.agent_mod.rag, "retrieve", lambda *a, **k: [dict(SNIP)])
    script = iter([_resp(calls=[("search_archive", '{"query": "gato"}')]), _resp("Tem gato [1].")])
    got = {}

    def fake_chat(prov, model, messages, **kw):
        got.setdefault("tools", []).append("tools" in kw)
        return next(script)
    monkeypatch.setattr(routes.ai, "chat", fake_chat)
    db_mod.create_user(email="ed@x.com", name="ed", password="secretpassword", role="editor")
    c = app_mod.app.test_client()
    c.post("/api/auth/login", json={"email": "ed@x.com", "password": "secretpassword"})
    r = c.post("/api/ask", json={"question": "tem gato?", "agent": True})
    ev = []
    for block in r.get_data(as_text=True).strip().split("\n\n"):
        e, d = block.split("\n", 1)
        ev.append((e.removeprefix("event: "), json.loads(d.removeprefix("data: "))))
    assert [e for e, _ in ev] == ["meta", "tool", "done"]
    assert ev[0][1]["agent"] is True and ev[1][1]["name"] == "search_archive"
    assert ev[2][1]["answer"] == "Tem gato [1]." and ev[2][1]["sources"][0]["video_name"] == "a"
    assert got["tools"] == [True, True]


def _fake_index(monkeypatch, paths):
    from shared import library
    monkeypatch.setattr(library, "_index_docs", lambda url, headers, index: (
        [{"video_path": p, "video_name": p.split("/")[-1], "folder": p.split("/")[0], "lang": "pt-BR"} for p in paths]
        if index == "videos" else []))
    return library


def test_list_videos_merges_catalog_and_index(monkeypatch):
    """The count must match the screen: a video with no speech or still processing counts too."""
    from shared import agent
    library = _fake_index(monkeypatch, ["a/a.mp4", "a/a.mp4"])
    monkeypatch.setattr(library.tags, "by_video", lambda: {})
    monkeypatch.setattr(library, "list_catalog_videos", lambda: [
        {"id": i, "play_path": p, "raw_path": p, "name": p.split("/")[-1], "folder": p.split("/")[0],
         "primary_lang": "pt-BR", "created_at": "2026-01-01", "job_status": s}
        for i, (p, s) in enumerate([("a/a.mp4", "completed"), ("b/mudo.mp4", "completed"), ("b/novo.mp4", "running")])])
    monkeypatch.setattr(library, "attach_tech", lambda videos: [
        {**v, "status": library.status_of(v["job_status"]), "tech": {
            "width": 1920, "height": 1080, "video_codec": "h264", "duration": 65, "resolution": "fhd",
            "orientation": "horizontal", "size": 1, "subtitle_languages": [],
            "audio": [{"codec": "aac", "language": "por"}] * (2 if v["video_path"] == "b/mudo.mp4" else 1)}}
        for v in videos])
    ctx = agent.Context("http://m", "k")
    out = agent._tool_list_videos(ctx, {})
    assert out.startswith("Total: 3 videos (1 with indexed transcript).")
    assert "mudo.mp4 [no indexed speech]" in out and "novo.mp4 [processing]" in out
    two = agent._tool_list_videos(ctx, {"audio_tracks": "2"})
    assert two.startswith("Total: 1 videos") and "2 audio track(s)" in two
    assert ctx.listed == {"type": "library", "total": 1, "query": "audio=2"}
    only_b = agent._tool_list_videos(ctx, {"folder": "b"})
    assert "mudo.mp4" in only_b and "novo.mp4" in only_b and "a.mp4 " not in only_b
    assert "this video" in agent.video_context(ctx, "b/mudo.mp4") and agent.video_context(ctx, "x") == ""


def test_video_count_leaves_out_audio_and_images(monkeypatch):
    """25 items in the archive, but only the videos are videos."""
    from shared import agent
    library = _fake_index(monkeypatch, ["a/a.mp4", "a/b.mp4", "a/c.mp3", "a/d.jpg"])
    monkeypatch.setattr(library, "list_catalog_videos", lambda: [])
    ctx = agent.Context("http://m", "k")
    everything = agent._tool_list_videos(ctx, {})
    assert everything.startswith("Total: 4 items (videos: 2, audio files: 1, images: 1)")
    assert agent._tool_list_videos(ctx, {"kind": "image"}).startswith("Total: 1 images")

    def ask(question):
        replies = iter([_resp(calls=[("list_videos", "{}")]), _resp("ok")])
        run = agent.Context("http://m", "k")
        list(agent.run_agent(lambda m, t: next(replies), run, [], question))
        return run.listed
    # the model left the filter out: the server adds it when the question is about videos
    for question in ("how many videos I have?", "quantos vídeos eu tenho?"):
        assert ask(question) == {"type": "library", "total": 2, "query": "kind=video"}, question
    for question in ("quantos itens tem no acervo?", "how many videos and images?", "quantos áudios tirei dos vídeos?"):
        assert ask(question)["total"] == 4, question


@pytest.mark.parametrize("lang,name", [("pt", "Brazilian Portuguese"), ("en", "English"), ("es", "Spanish"), ("xx", "English")])
def test_interface_language_settles_doubtful_questions(lang, name):
    from shared import agent, rag, skills
    seen = []

    def chat_fn(messages, tools):
        seen.append(messages[0]["content"])
        return _resp("ok")
    list(agent.run_agent(chat_fn, agent.Context("u", "k"), [], "42", lang=lang))
    assert seen[0].endswith(f"answer in {name}.")
    assert rag.build_messages("42?", [], lang=lang)[0]["content"].endswith(f"answer in {name}.")
    assert f"answer in {name}" in skills.build_messages({"body": "b"}, "v", "t", lang=lang)[0]["content"]


def test_list_videos_survives_catalog_failure(monkeypatch):
    from shared import agent
    library = _fake_index(monkeypatch, ["a/a.mp4"])
    def boom(*a, **k):
        raise RuntimeError("db")
    monkeypatch.setattr(library, "list_catalog_videos", boom)
    monkeypatch.setattr(library, "attach_tech", boom)
    assert agent._tool_list_videos(agent.Context("http://m", "k"), {}).startswith("Total: 1 videos")


def test_answer_without_consulting_is_not_accepted(monkeypatch):
    """The model answered from memory (and made things up): ask again and, if it insists, the server searches."""
    from shared import agent
    monkeypatch.setattr(agent.rag, "retrieve", lambda *a, **k: [dict(SNIP)])
    replies = iter([_resp("São 5 vídeos."), _resp("São 5 vídeos."), _resp("Aparece em [1].")])
    ev = list(agent.run_agent(lambda m, t: next(replies), agent.Context("u", "k"), [], "quantos têm gato?"))
    assert ev == [("tool", {"name": "search_archive", "args": {"query": "quantos têm gato?"}}), ("final", "Aparece em [1].")]


def test_old_answers_are_not_replayed_and_cited_video_is_read_again(monkeypatch):
    from shared import agent
    monkeypatch.setattr(agent, "_catalog", lambda ctx: [{"video_path": "/a.mp4", "video_name": "a", "segment_count": 1, "tech": {
        "width": 720, "height": 576, "video_codec": "mpeg2video", "audio": [{"codec": "ac3", "language": None}]}}])
    history = [{"role": "user", "content": "tem gato?"},
               {"role": "assistant", "content": "RESPOSTA ANTIGA", "sources": [dict(SNIP)]}]
    seen = []

    def chat_fn(messages, tools):
        seen.append((json.dumps(messages, ensure_ascii=False), tools))
        return _resp("720x576")
    ev = list(agent.run_agent(chat_fn, agent.Context("u", "k"), history, "e desse, qual é o codec?"))
    assert ev == [("final", "720x576")] and len(seen) == 1
    sent, tools = seen[0]
    assert tools is None and "720x576 mpeg2video" in sent and "tem gato?" in sent and "RESPOSTA ANTIGA" not in sent


def test_change_request_gets_read_only_reply_without_tools():
    from shared import agent
    seen = []

    def chat_fn(messages, tools):
        seen.append((messages[0]["content"], tools))
        return _resp("Eu só consulto.")
    ev = list(agent.run_agent(chat_fn, agent.Context("u", "k"), [], "Apague os vídeos sem áudio."))
    assert ev == [("final", "Eu só consulto.")] and seen == [(f"{agent.READ_ONLY} {agent.rag.language_rule('en', 'Apague os vídeos sem áudio.')}", None)]


def test_quoted_phrase_only_counts_when_really_said(monkeypatch):
    """Semantic search brings the "most similar"; the model claimed the sentence had been said."""
    from shared import agent
    ctx = agent.Context("u", "k")
    ctx.phrases = ["Bom dia"]
    monkeypatch.setattr(agent.rag, "retrieve", lambda *a, **k: [dict(SNIP, text="Tanto pra continuar vendo.")])
    assert agent._tool_search(ctx, {"query": "Bom dia"}) == '(no excerpt contains the phrase "Bom dia")' and not ctx.pool
    monkeypatch.setattr(agent.rag, "retrieve", lambda *a, **k: [dict(SNIP, text="Então, bom dia!")])
    assert "bom dia!" in agent._tool_search(ctx, {"query": "Bom dia"}) and len(ctx.pool) == 1


def test_which_question_takes_the_full_list_from_the_library(monkeypatch):
    """The small model omitted items (12 of 14): the list goes ready-made and the model's one is removed from the answer."""
    from shared import agent
    monkeypatch.setattr(agent, "_catalog", lambda ctx: [
        {"video_path": f"/{n}.mp4", "video_name": n, "folder": "", "tags": [], "status": "ready", "tech": None}
        for n in ("a", "b", "c")])
    ctx = agent.Context("u", "k")
    ctx.show_names = True
    assert "do not write them" in agent._tool_list_videos(ctx, {})
    assert [v["name"] for v in ctx.listed["videos"]] == ["a", "b", "c"]
    assert agent.drop_listed_names("São 3 vídeos:\n\n- a\n- b", ctx.listed) == "São 3 vídeos:"
    assert agent.drop_listed_names("É a.", None) == "É a."


@pytest.mark.parametrize("question, name", [("how many items are in the archive?", "English"),
                                            ("¿cuántos videos tengo?", "Spanish")])
def test_language_is_repeated_after_the_tool_result(monkeypatch, question, name):
    """The small model answered in the language of the data it had just read."""
    from shared import agent
    monkeypatch.setattr(agent, "run_tool", lambda *a: "Total: 3 videos.")
    replies = iter([_resp("", [("list_videos", "{}")]), _resp("ok")])
    seen = []

    def chat_fn(messages, tools):
        seen.append([m["content"] for m in messages if m["role"] == "tool"])
        return next(replies)
    list(agent.run_agent(chat_fn, agent.Context("u", "k"), [], question, lang="pt"))
    assert seen[-1] == [f"Total: 3 videos.\n\n(Answer in {name}, whatever language the data is in."
                        f"{agent._SENTENCE['list_videos']})"]
