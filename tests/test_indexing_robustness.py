"""Robustness of writing to Meilisearch (Ollama/embedder unavailable).

No external services: simulated Meilisearch index; temporary SQLite database.
"""

from __future__ import annotations

import sys
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "indexer"))


class FakeIndex:
    """Simulates an index: `outcomes` defines the status of each task, in order
    (the last one repeats). Only applies the documents when the task succeeds."""

    def __init__(self, outcomes=("succeeded",), uid="videos"):
        self.uid = uid
        self.outcomes = list(outcomes)
        self.calls = 0
        self.docs: dict[str, dict] = {}
        self._pending: dict[int, tuple[str, list]] = {}

    def _enqueue(self, op, docs):
        self.calls += 1
        self._pending[self.calls] = (op, docs)
        return {"task_uid": self.calls}

    def add_documents(self, docs):
        return self._enqueue("add", docs)

    def update_documents(self, docs):
        return self._enqueue("update", docs)

    def delete_documents(self, ids=None, filter=None):
        if filter is not None:
            self.filters = getattr(self, "filters", []) + [filter]
            return self._enqueue("delete_filter", [k for k, d in self.docs.items()
                                                   if f'"{d.get("video_path")}"' in filter])
        return self._enqueue("delete", ids)

    def wait_for_task(self, uid, timeout_in_ms=None, interval_in_ms=None):
        status = self.outcomes[min(uid - 1, len(self.outcomes) - 1)]
        op, docs = self._pending.pop(uid)
        if status == "succeeded":
            for d in docs:
                if op in ("delete", "delete_filter"):
                    self.docs.pop(d, None)
                else:
                    self.docs.setdefault(d["id"], {}).update(d)
            return {"status": status}
        return {"status": status, "error": {"message": "Error while generating embeddings: ollama down"}}


@pytest.fixture()
def indexer(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vidfind.db"))
    monkeypatch.setenv("INDEX_RETRY_BACKOFF", "0")
    import shared.db as db_mod
    import indexer as idx

    importlib.reload(db_mod)
    idx = importlib.reload(idx)
    monkeypatch.setattr(idx, "ollama_reachable", lambda: True)
    idx.init_db()
    return idx


def test_task_fails_then_succeeds(indexer):
    index = FakeIndex(["failed", "succeeded"])
    indexer.index_documents(index, [{"id": "a", "text": "oi"}])
    assert index.calls == 2 and "a" in index.docs


def test_task_always_fails_raises(indexer):
    index = FakeIndex(["failed"])
    with pytest.raises(indexer.IndexWriteError, match="ollama down"):
        indexer.index_documents(index, [{"id": "a"}])
    assert index.calls == indexer.INDEX_WRITE_RETRIES and not index.docs


def test_embedding_failure_with_ollama_down_fails_fast(indexer, monkeypatch):
    monkeypatch.setattr(indexer, "ollama_reachable", lambda: False)
    index = FakeIndex(["failed"])
    with pytest.raises(indexer.IndexWriteError, match="Ollama indisponível"):
        indexer.index_documents(index, [{"id": "a"}])
    assert index.calls == 1


def test_empty_docs_is_noop(indexer):
    index = FakeIndex()
    indexer.index_documents(index, [])
    assert index.calls == 0


# ── step / job ───────────────────────────────────────────────────────────────

def _make_job(indexer, tmp_path, options):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    vid = indexer.upsert_video(raw_path=str(video), name="v.mp4", folder="RAW")["id"]
    return indexer.create_job(video_id=vid, created_by=None, options=options)["id"]


def _run(indexer, job_id, sub, vis):
    from shared.db import claim_next_job, get_job_detail

    job = claim_next_job("w1")
    assert job and job["id"] == job_id
    indexer.execute_job(job, sub, vis, "w1")
    return get_job_detail(job_id)


@pytest.fixture()
def subtitle_job(indexer, tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "SRT_PATH", str(tmp_path / "srt"))
    monkeypatch.setattr(indexer, "transcribe_audio",
                        lambda path, lang: "1\n00:00:00,000 --> 00:00:02,000\nOlá mundo\n")
    return _make_job(indexer, tmp_path, {"primary_lang": "pt-BR", "extra_langs": [],
                                         "generate_scenes": False, "resolutions": []})


def test_subtitle_step_fails_and_retry_completes(indexer, subtitle_job):
    from shared.db import control_job

    sub, vis = FakeIndex(["failed"]), FakeIndex(uid="video_scenes")
    detail = _run(indexer, subtitle_job, sub, vis)
    assert detail["status"] == "failed"
    step = next(s for s in detail["steps"] if s["step_type"].startswith("subtitle"))
    assert step["status"] == "failed" and "ollama down" in (step["error_message"] or "")
    assert not sub.docs  # nothing "done" without documents

    control_job(subtitle_job, "retry")
    sub.outcomes = ["succeeded"]
    sub.calls = 0
    detail = _run(indexer, subtitle_job, sub, vis)
    assert detail["status"] == "completed" and len(sub.docs) == 1


def test_scenes_batched_and_checkpoint_only_after_flush(indexer, tmp_path, monkeypatch):
    from shared.db import control_job, get_job_detail

    monkeypatch.setattr(indexer, "SCENES_FLUSH_EVERY", 3)
    monkeypatch.setattr(indexer, "get_video_duration", lambda p: 20.0)
    monkeypatch.setattr(indexer, "extract_frame", lambda v, s, d: None if s < 0 else str(tmp_path / f"f{int(s)}.jpg"))
    monkeypatch.setattr(indexer, "describe_frame", lambda f, lang: f"cena {f}")
    job_id = _make_job(indexer, tmp_path, {"primary_lang": "pt-BR", "extra_langs": [], "generate_subtitles": False,
                                           "generate_scenes": True, "timebox_interval": 2, "resolutions": []})
    # 10 frames, batches of 3 → tasks 1..4; the 2nd always fails (3 attempts).
    vis = FakeIndex(["succeeded", "failed", "failed", "failed", "succeeded"], uid="video_scenes")
    detail = _run(indexer, job_id, FakeIndex(), vis)
    assert detail["status"] == "failed"
    step = next(s for s in detail["steps"] if s["step_type"].startswith("scenes"))
    assert step["checkpoint"]["last_frame_sec"] == 4  # only the 1st batch (0,2,4) confirmed
    assert len(vis.docs) == 3

    control_job(job_id, "retry")
    detail = _run(indexer, job_id, FakeIndex(), vis)
    assert detail["status"] == "completed" and len(vis.docs) == 10


# ── maintenance ──────────────────────────────────────────────────────────────

def test_maintenance_does_not_mark_version_on_failure(indexer, monkeypatch):
    subs = [{"id": "s1", "video_path": "v", "lang": "pt-BR", "start": 0, "text": "oi", "context": None}]
    scenes = [{"id": "c1", "description": "I'm sorry, I cannot assist with this request."}]
    monkeypatch.setattr(indexer, "_fetch_all_documents",
                        lambda uid, fields: subs if uid == indexer.INDEX_NAME else scenes)
    sub, vis = FakeIndex(["succeeded"]), FakeIndex(["failed"], uid="video_scenes")

    indexer.run_index_maintenance(sub, vis)
    assert indexer.get_setting("index_maintenance_version", "") == ""

    vis.outcomes, vis.calls = ["succeeded"], 0
    indexer.run_index_maintenance(sub, vis)
    assert indexer.get_setting("index_maintenance_version", "") == indexer.MAINTENANCE_VERSION


def test_video_without_audio_skips_subtitle(indexer, tmp_path, monkeypatch):
    from shared.db import claim_next_job, get_job_detail

    monkeypatch.setattr(indexer, "SRT_PATH", str(tmp_path / "srt"))
    monkeypatch.setattr(indexer, "has_audio_stream", lambda p: False)
    job_id = _make_job(indexer, tmp_path, {"primary_lang": "pt-BR", "extra_langs": [],
                                           "generate_scenes": False, "resolutions": []})
    sub = FakeIndex()
    detail = _run(indexer, job_id, sub, FakeIndex(uid="video_scenes"))
    assert detail["status"] == "completed" and sub.calls == 0
    step = next(s for s in detail["steps"] if s["step_type"].startswith("subtitle"))
    assert step["status"] == "skipped" and step["checkpoint"]["reason"] == "no_audio"


def test_only_hallucinated_speech_is_skipped(indexer, tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "SRT_PATH", str(tmp_path / "srt"))
    monkeypatch.setattr(indexer, "has_audio_stream", lambda p: True)
    monkeypatch.setattr(indexer, "transcribe_audio", lambda p, l: (
        "1\n00:00:00,000 --> 00:00:02,000\nLegendas pela comunidade Amara.org\n\n"
        "2\n00:00:02,000 --> 00:00:04,000\nObrigado por assistir!\n"))
    job_id = _make_job(indexer, tmp_path, {"primary_lang": "pt-BR", "extra_langs": ["en"],
                                           "generate_scenes": False, "resolutions": []})
    sub = FakeIndex()
    detail = _run(indexer, job_id, sub, FakeIndex(uid="video_scenes"))
    assert detail["status"] == "completed" and not sub.docs
    steps = {s["step_type"]: s for s in detail["steps"]}
    assert steps["subtitle:pt-BR"]["checkpoint"]["reason"] == "no_speech"
    assert steps["translate_sub:en"]["status"] == "skipped"


@pytest.mark.parametrize("text,expected", [
    ("Legendas pela comunidade Amara.org", True),
    ("Obrigado por assistir!", True),
    ("Thank you for watching.", True),
    ("♪♪", True),
    ("Obrigado por assistir a nossa apresentação sobre a obra", False),
    ("A legenda do projeto está na prancha", False),
    ("Bom dia a todos, sejam bem-vindos", False),
])
def test_is_whisper_hallucination(indexer, text, expected):
    assert indexer.is_whisper_hallucination(text) is expected


def test_replace_scenes_clears_old_scenes_once(indexer, tmp_path, monkeypatch):
    from shared.db import control_job

    monkeypatch.setattr(indexer, "SCENES_FLUSH_EVERY", 2)
    monkeypatch.setattr(indexer, "get_video_duration", lambda p: 8.0)
    monkeypatch.setattr(indexer, "extract_frame", lambda v, s, d: str(tmp_path / f"f{int(s)}.jpg"))
    monkeypatch.setattr(indexer, "describe_frame", lambda f, lang: "cena nova")
    job_id = _make_job(indexer, tmp_path, {"primary_lang": "pt-BR", "extra_langs": [], "generate_subtitles": False,
                                           "generate_scenes": True, "replace_scenes": True,
                                           "timebox_interval": 2, "resolutions": []})
    video = str(tmp_path / "v.mp4")
    vis = FakeIndex(uid="video_scenes")
    vis.docs = {"old_7s": {"id": "old_7s", "video_path": video, "description": "llava antigo"},
                "outro": {"id": "outro", "video_path": "/outro.mp4", "description": "fica"}}
    # task 1 = delete, 2 = batch ok, 3..5 = batch fails → retry must not delete again
    vis.outcomes = ["succeeded", "succeeded", "failed", "failed", "failed", "succeeded"]
    detail = _run(indexer, job_id, FakeIndex(), vis)
    assert detail["status"] == "failed"
    assert "old_7s" not in vis.docs and "outro" in vis.docs and len(vis.filters) == 1

    control_job(job_id, "retry")
    detail = _run(indexer, job_id, FakeIndex(), vis)
    assert detail["status"] == "completed" and len(vis.filters) == 1
    assert sorted(k for k in vis.docs if k != "outro") == [
        f"scene_{indexer.file_id(video)}_pt-BR_{s}" for s in (0, 2, 4, 6)]
