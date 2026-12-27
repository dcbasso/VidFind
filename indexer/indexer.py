#!/usr/bin/env python3
# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""
Persistent worker of the VidFind v3.0 processing pipeline.
- Consumes a prioritized queue in SQLite (WAL) with atomic claim (ready for N workers)
- Automatically recovers jobs interrupted by a power cut (heartbeat)
- Supports pause, resume and cancel, preserving per-step/frame checkpoints
- Runs:
  1. FFmpeg transcoding (720p / 1080p / 4k) with real progress
  2. Whisper subtitles in the primary language (pt-BR, en, es)
  3. Subtitle translation into additional languages via Ollama
  4. Visual scene description (LLaVA/Ollama) with a configurable interval (2s–10s) and frame-by-frame checkpoint
  5. Scene translation into additional languages via Ollama
"""

from __future__ import annotations

import os
import re
import sys
import json
import time
import socket
import base64
import hashlib
import shutil
import argparse
import tempfile
import threading
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import requests
import meilisearch

from shared import audio_edit, audio_quality, conversion, convert, derived, imagegen, speakers, tech, upscaling, video, webcopy
from shared.media import is_audio, probe_video, run_ffprobe
from shared.db import (
    WHISPER_LANG_MAP,
    LANG_LABELS,
    init_db,
    get_setting,
    set_setting,
    recover_stale_jobs,
    claim_next_job,
    add_create_image_tokens,
    add_step_tokens,
    claim_create_image,
    count_running_jobs,
    finish_create_image,
    get_create_image,
    get_create_item_data,
    requeue_running_images,
    update_heartbeat,
    get_job_status,
    update_step,
    finalize_job,
    update_video_play_path,
    register_video_file,
    list_video_files,
    video_indexing_started,
    upsert_video,
    create_job,
    get_video_by_id,
    get_video_by_path,
    get_edit_plan,
    set_edit_output,
    get_conversion,
    set_conversion_output,
)

VIDEOS_PATH            = os.environ.get("VIDEOS_PATH", "/videos")
SCAN_SUBDIR            = os.environ.get("VIDEO_SCAN_SUBDIR", "")
SRT_PATH               = os.environ.get("SRT_OUTPUT_PATH", "/srt")
MEILI_URL              = os.environ.get("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY              = os.environ.get("MEILI_KEY", "changeme123")
WHISPER_URL            = os.environ.get("WHISPER_URL", "http://whisper-worker:9000")
OLLAMA_URL             = os.environ.get("OLLAMA_URL", "http://ollama:11434")
OLLAMA_MODEL           = os.environ.get("OLLAMA_MODEL", "qwen2.5vl:7b")
# Whisper: the voice filter (VAD) cuts excerpts without speech (music, noise), where the
# model tends to make up sentences. Only applies to ASR_ENGINE=faster_whisper.
WHISPER_VAD            = os.environ.get("WHISPER_VAD", "true").strip().lower() in ("1", "true", "yes")
# Low temperature reduces hallucination in scene descriptions.
VISION_TEMPERATURE     = float(os.environ.get("OLLAMA_VISION_TEMPERATURE", "0.1"))
OLLAMA_TRANSLATE_MODEL = os.environ.get("OLLAMA_TRANSLATE_MODEL", "") or OLLAMA_MODEL
TIMEBOX_INTERVAL       = int(os.environ.get("TIMEBOX_INTERVAL", "10"))
# Semantic search: embedding model served by Ollama (empty = disabled).
# Meilisearch calls Ollama directly to generate the document vectors.
OLLAMA_EMBED_MODEL     = os.environ.get("OLLAMA_EMBED_MODEL", "paraphrase-multilingual").strip()
EMBEDDER_NAME          = "default"
# Short subtitle segments ("clientes.") produce generic vectors. For the
# embedding, each segment is vectorized together with its neighbors up to this size.
CONTEXT_MIN_CHARS      = int(os.environ.get("EMBED_CONTEXT_MIN_CHARS", "200"))
CONTEXT_MAX_RADIUS     = 2
MAINTENANCE_VERSION    = "1"
INDEX_NAME             = "videos"
SCENES_INDEX           = "video_scenes"
POLL_SECONDS           = float(os.environ.get("WORKER_POLL_SECONDS", "3"))
TECH_SCAN_SECONDS      = 15
# Writing to Meilisearch: with an embedder configured, each task depends on Ollama
# to generate the vectors. We wait for the task and retry before failing.
INDEX_TASK_TIMEOUT_S   = int(os.environ.get("INDEX_TASK_TIMEOUT", "900"))
INDEX_WRITE_RETRIES    = int(os.environ.get("INDEX_WRITE_RETRIES", "3"))
INDEX_RETRY_BACKOFF_S  = float(os.environ.get("INDEX_RETRY_BACKOFF", "5"))
# Scenes: written in a batch every N frames (the checkpoint follows the batch).
SCENES_FLUSH_EVERY     = max(1, int(os.environ.get("SCENES_FLUSH_EVERY", "10")))

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".mxf", ".mpg", ".mpeg", ".vob", ".ts", ".m2ts", ".mts", ".avi"}

NVIDIA: dict = {"available": False, "codecs": []}      # filled in by the startup test

RES_HEIGHTS = {
    "720p": 720,
    "1080p": 1080,
    "4k": 2160,
}

# Restrictive prompt: vision models tend to "complete" the scene with objects and
# purposes that do not exist (e.g. an office with a bookshelf in a kitchen).
DESCRIBE_PROMPTS = {
    "pt-BR": (
        "Descreva em português do Brasil apenas o que é claramente visível nesta imagem. "
        "Não suponha objetos, marcas, finalidades ou ações que não estejam evidentes; "
        "se algo for incerto, omita. Seja conciso (1-2 frases)."
    ),
    "en": (
        "Describe in English only what is clearly visible in this image. "
        "Do not assume objects, brands, purposes or actions that are not evident; "
        "if something is uncertain, leave it out. Be concise (1-2 sentences)."
    ),
    "es": (
        "Describe en español solo lo que es claramente visible en esta imagen. "
        "No supongas objetos, marcas, finalidades ni acciones que no sean evidentes; "
        "si algo es incierto, omítelo. Sé conciso (1-2 frases)."
    ),
}


class JobInterrupted(Exception):
    """Raised when a job is paused or canceled mid-execution."""
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # 'paused' or 'canceled'


# ── Helpers ──────────────────────────────────────────────────────────────────

def srt_time_to_seconds(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def to_srt_time(seconds: float) -> str:
    s = float(seconds)
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = int(s % 60)
    ms = int(round((s - int(s)) * 1000))
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def build_srt(segments: list[dict]) -> str:
    parts = []
    for i, seg in enumerate(segments, 1):
        parts.append(f"{i}\n{to_srt_time(seg['start'])} --> {to_srt_time(seg['end'])}\n{seg['text']}")
    return "\n\n".join(parts)


def parse_srt(srt_text: str) -> list[dict]:
    blocks = re.split(r"\n\n+", srt_text.strip())
    segments = []
    for block in blocks:
        lines = block.strip().splitlines()
        if len(lines) < 3:
            continue
        try:
            times = lines[1].split(" --> ")
            start = srt_time_to_seconds(times[0].strip())
            end   = srt_time_to_seconds(times[1].strip())
            text  = " ".join(lines[2:]).strip()
            if text:
                segments.append({"start": start, "end": end, "text": text})
        except Exception:
            continue
    return segments


def format_timestamp(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def file_id(path: str) -> str:
    return hashlib.md5(path.encode()).hexdigest()


def check_interrupt(job_id: int) -> None:
    status = get_job_status(job_id)
    if status == "paused":
        raise JobInterrupted("paused")
    if status in ("canceling", "canceled"):
        raise JobInterrupted("canceled")


def wait_for_service(url: str, name: str, retries: int = 20, delay: int = 5):
    print(f"⏳ Waiting for {name}...", flush=True)
    for i in range(retries):
        try:
            r = requests.get(url, timeout=3)
            if r.status_code < 500:
                print(f"✅ {name} available.", flush=True)
                return True
        except Exception:
            pass
        print(f"   {name} attempt {i+1}/{retries}...", flush=True)
        time.sleep(delay)
    print(f"⚠️  {name} did not respond for now — the worker will try again when there are jobs.", flush=True)
    return False


# ── Embedding context & LLM refusal detection ───────────────────────────────

def build_context(texts: list[str], i: int) -> str:
    """Text of segment i plus its neighbors (chronological order) up to
    CONTEXT_MIN_CHARS or CONTEXT_MAX_RADIUS segments on each side."""
    lo = hi = i
    def size() -> int:
        return sum(len(t) for t in texts[lo:hi + 1])
    for _ in range(CONTEXT_MAX_RADIUS):
        if size() >= CONTEXT_MIN_CHARS:
            break
        lo = max(0, lo - 1)
        hi = min(len(texts) - 1, hi + 1)
    return " ".join(t.strip() for t in texts[lo:hi + 1] if t and t.strip())


_REFUSAL_RE = re.compile(
    r"\b(as an ai\b"
    r"|(i can(no|')t|i(?: am|'m) (?:not able|unable)( to)?|n[ãa]o (posso|consigo)|no puedo)\s+"
    r"(assist|help|provide|describe|fulfill|comply|ajudar|fornecer|descrever|atender|ayudar|proporcionar|describir))",
    re.IGNORECASE,
)


def is_refusal(text: str | None) -> bool:
    """LLM refusal answer ("I'm sorry, I cannot assist…") in pt/en/es.
    Only looks at the start of the answer: refusals come in the very first sentence."""
    return bool(text) and bool(_REFUSAL_RE.search(text.strip()[:120]))


# ── Meilisearch setup ────────────────────────────────────────────────────────

class IndexWriteError(RuntimeError):
    """Writing to Meilisearch failed even after the retries."""


def _task_field(task, name: str):
    return task.get(name) if isinstance(task, dict) else getattr(task, name, None)


def ollama_reachable() -> bool:
    try:
        return requests.get(f"{OLLAMA_URL}/api/tags", timeout=5).status_code == 200
    except Exception:
        return False


def index_documents(index, docs, op: str = "add", job_id: int | None = None) -> None:
    """Sends documents to Meilisearch, waits for the task and checks the status.

    `op`: add | update | delete (`docs` = list of IDs) | delete_filter (`docs` = filter).
    Failure → retries with backoff; if it persists, raises IndexWriteError
    so the step ends in error (the job goes back to the queue with retry). The IDs are
    deterministic, so rewriting the same batch is idempotent."""
    if not docs:
        return
    send = {"add": index.add_documents, "update": index.update_documents,
            "delete": index.delete_documents,
            "delete_filter": lambda expr: index.delete_documents(filter=expr)}[op]
    count = "?" if op == "delete_filter" else len(docs)
    last_err = None
    for attempt in range(1, INDEX_WRITE_RETRIES + 1):
        try:
            info = send(docs)
            task = index.wait_for_task(_task_field(info, "task_uid"),
                                       timeout_in_ms=INDEX_TASK_TIMEOUT_S * 1000,
                                       interval_in_ms=200)
            status = _task_field(task, "status")
            if status == "succeeded":
                return
            err = _task_field(task, "error") or {}
            msg = err.get("message") if isinstance(err, dict) else str(err)
            last_err = f"task {status}: {msg or 'sem detalhes'}"
            # Meilisearch already retries the embedding for ~9 min before failing the
            # task; if Ollama is still down, further attempts only block the queue.
            if "embed" in (msg or "").lower() and not ollama_reachable():
                raise IndexWriteError(
                    f"Ollama indisponível: falha ao gerar embeddings de {count} documento(s) "
                    f"no índice '{getattr(index, 'uid', '?')}' ({last_err}). Religue o Ollama e use 'tentar de novo'."
                )
        except IndexWriteError:
            raise
        except Exception as e:  # network, task timeout, etc.
            last_err = f"{type(e).__name__}: {e}"
        tag = f"job #{job_id} " if job_id else ""
        print(f"⚠️  {tag}write to index '{getattr(index, 'uid', '?')}' failed "
              f"(attempt {attempt}/{INDEX_WRITE_RETRIES}): {last_err}", flush=True)
        if attempt < INDEX_WRITE_RETRIES:
            time.sleep(INDEX_RETRY_BACKOFF_S * (2 ** (attempt - 1)))
    raise IndexWriteError(
        f"Falha ao gravar {count} documento(s) no índice '{getattr(index, 'uid', '?')}' "
        f"após {INDEX_WRITE_RETRIES} tentativas ({last_err}). Verifique o Ollama/embedder."
    )


def _wait_tasks(client: meilisearch.Client, tasks):
    for task in tasks:
        client.wait_for_task(task.task_uid)


def setup_indexes(client: meilisearch.Client):
    try:
        client.create_index(INDEX_NAME, {"primaryKey": "id"})
    except Exception:
        pass
    sub_index = client.index(INDEX_NAME)
    _wait_tasks(client, [
        sub_index.update_searchable_attributes(["text", "video_name", "folder"]),
        sub_index.update_filterable_attributes(["video_path", "folder", "lang"]),
        sub_index.update_sortable_attributes(["start"]),
    ])

    try:
        client.create_index(SCENES_INDEX, {"primaryKey": "id"})
    except Exception:
        pass
    vis_index = client.index(SCENES_INDEX)
    _wait_tasks(client, [
        vis_index.update_searchable_attributes(["description", "video_name", "folder"]),
        vis_index.update_filterable_attributes(["video_path", "folder", "lang"]),
        vis_index.update_sortable_attributes(["start"]),
    ])
    print(f"✅ Indexes '{INDEX_NAME}' and '{SCENES_INDEX}' configured.", flush=True)
    run_index_maintenance(sub_index, vis_index)
    setup_embedders(client, sub_index, vis_index)
    return sub_index, vis_index


# ── Semantic search (embeddings) ─────────────────────────────────────────────

def ensure_ollama_model(model: str) -> bool:
    """Downloads the model into Ollama if it is not there yet (pull is idempotent)."""
    try:
        tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=10).json().get("models", [])
        names = {m.get("name", "") for m in tags}
        if model in names or f"{model}:latest" in names:
            return True
        print(f"⬇️  Downloading embedding model '{model}' into Ollama...", flush=True)
        r = requests.post(f"{OLLAMA_URL}/api/pull", json={"model": model, "stream": False}, timeout=3600)
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"⚠️  Could not prepare model '{model}' in Ollama: {e}", flush=True)
        return False


def _embedder_settings(template: str) -> dict:
    return {
        EMBEDDER_NAME: {
            "source": "ollama",
            "url": f"{OLLAMA_URL.rstrip('/')}/api/embed",
            "model": OLLAMA_EMBED_MODEL,
            "documentTemplate": template,
            "documentTemplateMaxBytes": 1000,
        }
    }


def _fetch_all_documents(index_uid: str, fields: list[str]) -> list[dict]:
    headers = {"Authorization": f"Bearer {MEILI_KEY}", "Content-Type": "application/json"}
    docs, offset, page = [], 0, 1000
    while True:
        r = requests.post(
            f"{MEILI_URL}/indexes/{index_uid}/documents/fetch",
            headers=headers,
            json={"offset": offset, "limit": page, "fields": fields},
            timeout=60,
        )
        r.raise_for_status()
        batch = r.json().get("results", [])
        docs.extend(batch)
        if len(batch) < page:
            return docs
        offset += page


def run_index_maintenance(sub_index, vis_index) -> None:
    """One-off (versioned) maintenance of the already indexed archive:
    - fills in subtitle `context` (embedding with neighbors);
    - removes scenes saved with an LLM refusal.
    Only updates documents that change; does not reprocess videos."""
    if get_setting("index_maintenance_version", "") == MAINTENANCE_VERSION:
        return
    try:
        subs = _fetch_all_documents(INDEX_NAME, ["id", "video_path", "lang", "start", "text", "context"])
        groups: dict[tuple, list[dict]] = {}
        for d in subs:
            groups.setdefault((d.get("video_path"), d.get("lang")), []).append(d)
        updates = []
        for docs in groups.values():
            docs.sort(key=lambda d: float(d.get("start") or 0))
            texts = [d.get("text") or "" for d in docs]
            for i, d in enumerate(docs):
                ctx = build_context(texts, i)
                if d.get("context") != ctx:
                    updates.append({"id": d["id"], "context": ctx})
        for i in range(0, len(updates), 1000):
            index_documents(sub_index, updates[i:i + 1000], op="update")

        scenes = _fetch_all_documents(SCENES_INDEX, ["id", "description"])
        bad = [d["id"] for d in scenes if is_refusal(d.get("description"))]
        if bad:
            index_documents(vis_index, bad, op="delete")

        # Only records the version after all tasks finished successfully.
        set_setting("index_maintenance_version", MAINTENANCE_VERSION)
        print(
            f"🧹 Index maintenance: {len(updates)} subtitle(s) with context, "
            f"{len(bad)} scene(s) with an LLM refusal removed.",
            flush=True,
        )
    except Exception as e:
        print(f"⚠️  Index maintenance failed (will retry on the next start): {e}", flush=True)


def setup_embedders(client: meilisearch.Client, sub_index, vis_index) -> None:
    """Configures the embedder on both indexes.

    On receiving the embedder, Meilisearch generates in the background the vectors of ALL
    already indexed documents — old videos do not need to be reprocessed.
    Sending the same configuration again does not trigger a new vectorization.
    """
    if not OLLAMA_EMBED_MODEL:
        print("ℹ️  Semantic search disabled (OLLAMA_EMBED_MODEL empty).", flush=True)
        return
    if not ensure_ollama_model(OLLAMA_EMBED_MODEL):
        print("⚠️  Semantic search unavailable; keyword search keeps working.", flush=True)
        return
    try:
        tasks = [
            sub_index.update_settings({"embedders": _embedder_settings(
                "{% if doc.context %}{{doc.context}}{% else %}{{doc.text}}{% endif %}"
            )}),
            vis_index.update_settings({"embedders": _embedder_settings("{{doc.description}}")}),
        ]
        # Does not wait for vectorization to finish: on large archives it can take hours
        # and the worker must keep processing the queue.
        print(
            f"🧠 Embedder '{OLLAMA_EMBED_MODEL}' configured "
            f"(tasks {', '.join(str(t.task_uid) for t in tasks)}); vectorizing in the background.",
            flush=True,
        )
    except Exception as e:
        print(f"⚠️  Failed to configure the embedder in Meilisearch: {e}", flush=True)


# ── FFmpeg / Media helpers ───────────────────────────────────────────────────

def get_video_duration(video_path: str) -> float | None:
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ], capture_output=True, text=True, timeout=30)
        return float(result.stdout.strip())
    except Exception:
        return None


def _target_transcode_path(raw_path: str, res_token: str) -> Path:
    base = Path(VIDEOS_PATH).resolve()
    raw = Path(raw_path).resolve()
    try:
        rel = raw.relative_to(base)
        parts = rel.parts
        sub_parts = parts[1:-1] if parts and parts[0] == "RAW" else parts[:-1]
    except ValueError:
        sub_parts = ()
    dest_dir = base.joinpath(res_token, *sub_parts)
    dest_dir.mkdir(parents=True, exist_ok=True)
    return dest_dir / f"{raw.stem}_{res_token}.mp4"


def run_transcode_step(job: dict, step: dict, res_token: str, worker_id: str) -> str:
    """Old API (`resolutions`): fixed H.264 in 4k/1080p/720p."""
    spec = {**conversion.DEFAULT_SPEC, "height": RES_HEIGHTS.get(res_token, 720)}
    out_path = _target_transcode_path(job["raw_path"], res_token)
    return _convert(job, step, conversion.effective(spec, None, None), out_path, res_token, worker_id)


def run_convert_step(job: dict, step: dict, index: int, worker_id: str) -> str | None:
    """One conversion profile = one step. The settings come from the copy stored in the job."""
    items = job["options"]["conversions"]
    item, raw_path = items[index], job["raw_path"]
    info = (probe_video(Path(raw_path)) or {}).get("video") or {}
    plans = []
    for c in items[: index + 1]:
        e = conversion.effective(c["spec"], info.get("height"), info.get("fps"))
        plans.append((e, _device_for(c["spec"].get("device", "auto"), e["codec"])[0]))
    eff, pref = plans[-1][0], item["spec"].get("device", "auto")
    if plans[-1] in plans[:-1]:      # e.g. 1080p and 4K from a 720p original would produce the same file
        update_step(step["id"], status="skipped", progress_pct=100.0, checkpoint={"reason": "duplicate"})
        return None
    token = item["spec"].get("token")
    if token and pref == "auto" and (token == "720p" or eff["height"] == item["spec"]["height"]):
        out_path = _target_transcode_path(raw_path, token)
    else:
        folder = _target_transcode_path(raw_path, "CONVERTED").parent
        out_path = folder / conversion.output_name(Path(raw_path).stem, job["video_id"], item["name"], eff, pref)
    return _convert(job, step, eff, out_path, item["name"], worker_id, pref)


UPSCALE_POLL = 2.0        # seconds between queries to the upscaling service


def detect_nvidia() -> None:
    NVIDIA.clear()
    NVIDIA.update(conversion.test_nvidia())
    set_setting("conversion_gpu", json.dumps(NVIDIA))
    set_setting("upscale_hardware", json.dumps(upscaling.detect_hardware()))
    print("🎞️  Converting on the NVIDIA GPU: " + (", ".join(NVIDIA["codecs"]) or f"indisponível ({NVIDIA['reason']})"), flush=True)


def _device_for(pref: str, codec: str) -> tuple[str, str | None]:
    return conversion.resolve_device(pref, get_setting("conversion_device", "auto"),
                                     get_setting("conversion_force_cpu", "0") == "1", codec, NVIDIA.get("codecs") or [])


def _convert(job: dict, step: dict, eff: dict, out_path: Path, label: str, worker_id: str, pref: str = "auto") -> str:
    done = {}
    if not (out_path.exists() and out_path.stat().st_size > 0):
        tmp_path = out_path.with_suffix(".tmp.mp4")
        device, note = _device_for(pref, eff["codec"])

        def encode(device: str) -> None:
            _run_ffmpeg(job, step, conversion.build_command(job["raw_path"], str(tmp_path), eff, device), label, worker_id)

        try:
            done = {"device": device, **({"note": note} if note else {})}
            started = time.monotonic()
            try:
                encode(done["device"])
            except RuntimeError as exc:
                if device != "nvidia":
                    raise
                print(f"⚠️  GPU failed, redoing on the CPU: {exc}", flush=True)
                done = {"device": "cpu", "gpu_error": str(exc)[-300:]}
                started = time.monotonic()
                encode("cpu")
            done["seconds"] = round(time.monotonic() - started, 1)
            os.replace(tmp_path, out_path)
        finally:
            tmp_path.unlink(missing_ok=True)
    height = ((probe_video(out_path) or {}).get("video") or {}).get("height") or eff["height"] or None
    size = out_path.stat().st_size
    register_video_file(job["video_id"], str(out_path), label, eff["codec"], height, size, done.get("device"), done.get("seconds"))
    if done:
        done["size_bytes"] = size
    if eff["codec"] == "h264":
        _use_in_player(job, str(out_path), height or 0)
    update_step(step["id"], status="completed", progress_pct=100.0, checkpoint=done or None)
    return str(out_path)


def _run_ffmpeg(job: dict, step: dict, cmd: list[str], label: str, worker_id: str) -> None:
    duration = job.get("duration") or get_video_duration(job["raw_path"]) or 0.0
    last_update = 0.0
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True)
        try:
            for line in proc.stdout:
                now = time.monotonic()
                if now - last_update >= 1.5:
                    check_interrupt(job["id"])
                    update_heartbeat(job["id"], worker_id)
                    last_update = now
                if line.startswith("out_time_us=") and duration > 0:
                    try:
                        pct = int(line.split("=", 1)[1]) / 1_000_000 / duration * 100
                    except ValueError:      # "N/A" at the start
                        continue
                    update_step(step["id"], progress_pct=min(99.0, max(0.0, pct)))
            rc = proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if rc != 0:
            err.seek(0)
            tail = err.read().decode(errors="replace").strip()[-300:]
            raise RuntimeError(f"ffmpeg falhou na conversão {label} (rc={rc}): {tail}")


def _use_in_player(job: dict, path: str, height: int) -> None:
    """Swaps the player file for a lightweight H.264 version (up to 1080p), only before the first indexing."""
    raw_path = job["raw_path"]
    current = job.get("play_path") or raw_path
    if current == path or video_indexing_started(job["video_id"]):
        return
    if current == raw_path:
        info = (probe_video(Path(raw_path)) or {}).get("video") or {}
        light = height <= 1080 and (height >= 720 or height >= (info.get("height") or 0))
        if not light and conversion.web_safe(raw_path, info.get("codec")):
            return
    else:
        cur_height = next((f["height"] or 0 for f in list_video_files(job["video_id"]) if f["path"] == current), 0)
        if not cur_height < height <= 1080:
            return
    update_video_play_path(job["video_id"], path)
    job["play_path"] = path


# ── Editing from an approved plan ────────────────────────────────────────────

def _edit_ffmpeg(job: dict, step: dict, cmd: list[str], total: float, worker_id: str, lo: float, hi: float) -> None:
    """Runs one ffmpeg of the edit; its progress takes the lo–hi range of the step."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    last = 0.0
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            now = time.monotonic()
            if now - last >= 1.5:
                check_interrupt(job["id"])
                update_heartbeat(job["id"], worker_id)
                last = now
            if line.startswith("out_time_us="):
                try:
                    done = min(1.0, int(line.split("=", 1)[1]) / 1_000_000.0 / total)
                    update_step(step["id"], progress_pct=max(lo, lo + (hi - lo) * done))
                except ValueError:
                    pass
        rc = proc.wait()
        if rc != 0 or not Path(cmd[-1]).exists():
            raise RuntimeError(f"ffmpeg falhou na edição (rc={rc})")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _ai_upscale(job: dict, step: dict, up: dict, src: Path, dst: Path, worker_id: str, lo: float, hi: float) -> None:
    """Asks the `upscaler` service for the upscale and follows it. Pausing or canceling the job cancels it there too."""
    body = {"engine": up["engine"], "src": str(src), "dst": str(dst), "side": up["height"]}
    try:
        run_id = upscaling.call("POST", "/run", body)["id"]
    except OSError as exc:
        raise RuntimeError(f"serviço de upscaling indisponível ou ocupado: {exc}")
    state, misses = {"status": "running"}, 0
    try:
        while state["status"] == "running":
            check_interrupt(job["id"])
            update_heartbeat(job["id"], worker_id)
            time.sleep(UPSCALE_POLL)
            try:
                state, misses = upscaling.call("GET", f"/run/{run_id}"), 0
            except OSError as exc:
                misses += 1
                if misses >= 10:
                    raise RuntimeError(f"o serviço de upscaling parou de responder: {exc}")
                continue
            update_step(step["id"], progress_pct=lo + (hi - lo) * state["progress"] / 100.0)
    finally:
        if state["status"] == "running":
            try:
                upscaling.call("DELETE", f"/run/{run_id}")
            except OSError:
                pass
    if state["status"] != "done" or not dst.exists():
        raise RuntimeError(f"a ampliação por IA falhou: {state.get('error') or state['status']}")


def run_edit_step(job: dict, step: dict, plan_id_s: str, worker_id: str) -> None:
    """Runs an ALREADY APPROVED edit plan. The ffmpeg command is built by shared.edits from
    a closed catalog; nothing the model wrote becomes a command line. The original is not touched."""
    from shared import edits

    row = get_edit_plan(int(plan_id_s), None)
    if not row or row["status"] != "approved":
        raise RuntimeError("plano de edição não aprovado")
    raw = job["raw_path"]
    src = raw if Path(raw).exists() else (job.get("play_path") or raw)
    if not Path(src).exists():
        raise RuntimeError("vídeo de origem não encontrado")
    duration = job.get("duration") or get_video_duration(src) or 0.0
    plan = edits.validate_plan(row["plan"], duration)     # revalidates: the duration may have changed since the plan
    segments = edits.base_segments(plan, duration)
    audio = has_audio_stream(src)
    vert = edits.op_of(plan, "vertical")
    up = edits.op_of(plan, "upscale")
    out = edits.op_of(plan, "output")
    device = _device_for(out["device"], out["codec"])[0] if out else "cpu"
    info = (probe_video(Path(src)) or {}).get("video") or {}
    if up:
        if not upscaling.ENGINES[up["engine"]]["implemented"]:
            raise RuntimeError(f"motor de upscaling indisponível: {up['engine']}")
        side = upscaling.source_side(info.get("width"), info.get("height"), vert["mode"] if vert else None)
        if side >= up["height"]:
            raise RuntimeError(f"o vídeo já tem {side}p: não há o que ampliar para {up['height']}p")

    out_dir = Path(VIDEOS_PATH) / ".edits" / str(row["id"])     # hidden folder: the scanner does not reindex it
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(src).stem).strip("_")[:60] or "video"
    out_path = out_dir / f"{slug}_edit.mp4"
    if out_path.exists() and out_path.stat().st_size > 0:        # resume: it was already done
        set_edit_output(row["id"], str(out_path))
        update_step(step["id"], status="completed", progress_pct=100.0)
        return
    tmp_path = out_path.with_suffix(".tmp.mp4")

    sil = edits.op_of(plan, "remove_silence")
    if sil and audio:
        update_step(step["id"], progress_pct=3.0)
        r = subprocess.run(["ffmpeg", "-nostats", "-vn", "-i", src, "-af",
                            f"silencedetect=noise={sil['threshold_db']}dB:d={sil['min_silence']}", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=3600)
        segments = edits.drop_silences(segments, edits.parse_silences(r.stderr))
    total = sum(e - s for s, e in segments)
    if total < edits.MIN_SEGMENT:
        raise RuntimeError("nada sobrou depois de remover os silêncios")

    srt_file = None
    if edits.op_of(plan, "burn_subtitles"):
        cues = None
        for cand in (job.get("play_path"), raw):
            if cand:
                dest = _srt_dest_for_video(cand, "", is_primary=True)
                if dest.exists():
                    cues = parse_srt(dest.read_text(encoding="utf-8", errors="replace"))
                    break
        if not cues:
            raise RuntimeError("o vídeo não tem legenda para gravar na imagem")
        srt_file = out_dir / "sub.srt"
        srt_file.write_text(edits.cues_to_srt(edits.remap_cues(cues, segments)), encoding="utf-8")

    mode = vert["mode"] if vert else None
    srt = str(srt_file) if srt_file else None
    pre_path, big_path = out_dir / "pre.tmp.mp4", out_dir / "big.tmp.mp4"
    def encode(source: str, parts, lo: float) -> None:
        for dev in dict.fromkeys((device, "cpu")):
            cmd = edits.build_ffmpeg(source, str(tmp_path), parts, audio, mode, srt, upscale=up, output=out,
                                     device=dev, src_fps=info.get("fps"))
            try:
                return _edit_ffmpeg(job, step, cmd, total, worker_id, lo, 99)
            except RuntimeError as exc:
                if dev == "cpu":
                    raise
                print(f"⚠️  GPU failed, redoing on the CPU: {exc}", flush=True)

    try:
        if up and upscaling.ENGINES[up["engine"]].get("service"):
            # 1) cut and crop at the original size  2) the AI upscales  3) final size, sharpness and subtitles
            _edit_ffmpeg(job, step, edits.build_ffmpeg(src, str(pre_path), segments, audio, mode, prepare=True),
                         total, worker_id, 5, 15)
            _ai_upscale(job, step, up, pre_path, big_path, worker_id, 15, 85)
            encode(str(big_path), [(0.0, total + 1)], 85)
        else:
            encode(src, segments, 5)
        os.replace(tmp_path, out_path)
    finally:
        for f in (tmp_path, pre_path, big_path, srt_file):
            if f:
                f.unlink(missing_ok=True)
    set_edit_output(row["id"], str(out_path))
    update_step(step["id"], status="completed", progress_pct=100.0, checkpoint={"output": str(out_path)})


def run_conv_step(job: dict, step: dict, conv_id_s: str, worker_id: str) -> None:
    """One output of the converter. The request is revalidated here; the original does not change."""
    row = get_conversion(int(conv_id_s))
    if not row:                                  # the person deleted it before its turn came
        update_step(step["id"], status="skipped", progress_pct=100.0, checkpoint={"reason": "deleted"})
        return
    source = job["raw_path"] if Path(job["raw_path"]).exists() else (job.get("play_path") or job["raw_path"])
    if convert.kind_of(row["spec"]) == "audio":
        return _run_audio_conv(job, step, row, source, worker_id)
    src = convert.source_info(source)
    externals = {}
    for ref in {t["src"] for t in row["tracks"] if t["src"].startswith("a")}:
        audio = get_video_by_id(int(ref[1:]))
        if not audio or not Path(audio["raw_path"]).is_file():
            raise RuntimeError("o áudio escolhido como faixa não existe mais")
        probe = run_ffprobe(Path(audio["raw_path"])) or {}
        codec = next((s.get("codec_name") for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
        externals[int(ref[1:])] = {"path": audio["raw_path"], "codec": codec}
    video = get_video_by_id(job["video_id"])
    src["fps_mode"] = (tech.get(job["video_id"]).get("video") or {}).get("fps_mode") \
        or tech.frame_timing(source).get("mode")            # technical data without this measure yet: measure now
    src.update(transcripts=convert.transcripts(VIDEOS_PATH, SRT_PATH, video), primary_lang=video.get("primary_lang"))
    spec, tracks = convert.validate(row["spec"], None if row["spec"]["acodec"] == "none" else row["tracks"], src, externals)

    out_path = convert.output_path(VIDEOS_PATH, job["video_id"], source, row["id"], spec["cont"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(f".tmp.{spec['cont']}")
    device = _device_for("auto", spec["vcodec"])[0] if spec["vcodec"] in ("h264", "h265") else "cpu"

    def encode(dev: str, burn: str | None) -> None:
        cmd = convert.build_command(source, str(tmp_path), spec, tracks, src, externals, dev, burn)
        _run_ffmpeg(job, step, cmd, step["label"], worker_id)

    work = tempfile.TemporaryDirectory()
    try:
        burn = _burn_source(source, spec, src, Path(work.name)) if spec["subs"] == "burn" else None
        try:
            encode(device, burn)
        except RuntimeError as exc:
            if device != "nvidia":
                raise
            print(f"⚠️  GPU failed, redoing on the CPU: {exc}", flush=True)
            device = "cpu"
            encode(device, burn)
        # an original that does not decode lets ffmpeg exit successfully with a file with nothing in it
        made = run_ffprobe(tmp_path) or {}
        if not any(s.get("codec_type") == "video" for s in made.get("streams", [])):
            raise RuntimeError("a conversão saiu vazia: o original pode estar corrompido")
        os.replace(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)
        work.cleanup()
    size = out_path.stat().st_size
    set_conversion_output(row["id"], str(out_path), size, "" if spec["vcodec"] == "orig" else device,
                          info=convert.output_info(str(out_path)))
    update_step(step["id"], status="completed", progress_pct=100.0, checkpoint={"size_bytes": size})


def _burn_source(source: str, spec: dict, src: dict, work: Path) -> str:
    """The chosen subtitle in an .srt with a path that is safe for the ffmpeg filter."""
    item, dest = convert.subtitles_of(spec, src)[0], work / "sub.srt"
    if "path" in item:
        shutil.copyfile(item["path"], dest)
    else:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", source, "-map", f"0:s:{item['n'] - 1}",
                        str(dest)], check=True, capture_output=True, timeout=600)
    if not dest.stat().st_size:
        raise RuntimeError("a legenda escolhida está vazia")
    return str(dest)


def _run_audio_conv(job: dict, step: dict, row: dict, source: str, worker_id: str) -> None:
    """Audio-only output, from an audio item or from a video's track."""
    src = convert.audio_source_info(source) if is_audio(source) else convert.source_info(source)
    spec, _ = convert.validate(row["spec"], None, src)
    ext = convert.extension(spec)
    out_path = convert.output_path(VIDEOS_PATH, job["video_id"], source, row["id"], ext)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(f".tmp.{ext}")
    try:
        try:
            cmd = convert.build_audio_command(source, str(tmp_path), spec, src)
        except audio_edit.AudioError as exc:
            raise RuntimeError("o trecho está mudo: não há o que normalizar" if exc.code == "silent"
                               else f"não foi possível medir o áudio ({exc.code})") from None
        _run_ffmpeg(job, step, cmd, step["label"], worker_id)
        made = run_ffprobe(tmp_path) or {}
        length = float((made.get("format") or {}).get("duration") or 0)
        if not length or not any(s.get("codec_type") == "audio" for s in made.get("streams", [])):
            raise RuntimeError("a conversão saiu vazia: o original pode estar corrompido")
        os.replace(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    size = out_path.stat().st_size
    set_conversion_output(row["id"], str(out_path), size, "")
    update_step(step["id"], status="completed", progress_pct=100.0, checkpoint={"size_bytes": size})
    if not is_audio(source):                     # audio taken from a video becomes an item of the archive
        try:
            derived.sync(VIDEOS_PATH)
        except Exception as e:                   # the conversion is done; the technical data loop tries again
            print(f"⚠️ Extracted audio item: {e}", flush=True)


def run_speakers_step(job: dict, step: dict, worker_id: str) -> None:
    """Separates the voices of the original. Does not touch subtitles or the index."""
    src = job["raw_path"] if Path(job["raw_path"]).exists() else (job.get("play_path") or job["raw_path"])
    if not Path(src).exists():
        raise RuntimeError("arquivo de origem não encontrado")
    if (job.get("duration") or get_video_duration(src) or 0) > speakers.MAX_SECONDS:
        raise RuntimeError("arquivo longo demais para separar as vozes (máximo 3 horas)")
    lines = []
    for cand in (job.get("play_path"), job["raw_path"]):
        if cand:
            srt = _srt_dest_for_video(cand, "", is_primary=True)
            if srt.exists():
                lines = [(c["start"], c["end"]) for c in parse_srt(srt.read_text(encoding="utf-8", errors="replace"))]
                break
    if not lines:
        raise RuntimeError("sem transcrição: as vozes são separadas a partir das falas")
    last = [0.0]

    def progress(done: float) -> None:
        if time.monotonic() - last[0] >= 2:
            last[0] = time.monotonic()
            check_interrupt(job["id"])
            update_heartbeat(job["id"], worker_id)
            update_step(step["id"], progress_pct=5 + 90 * done)

    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "voz.wav")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-map", "0:a:0", "-ac", "1",
                        "-ar", "16000", "-c:a", "pcm_s16le", wav], check=True, timeout=3600)
        turns = speakers.diarize(wav, lines, int(job["options"].get("speaker_count") or 0), progress)
    speakers.save(job["video_id"], turns)
    update_step(step["id"], status="completed", progress_pct=100.0)


# ── Whisper & Translation ────────────────────────────────────────────────────

def _srt_dest_for_video(video_path: str, lang: str, is_primary: bool) -> Path:
    base = Path(VIDEOS_PATH).resolve()
    vp = Path(video_path).resolve()
    try:
        rel = vp.relative_to(base)
    except ValueError:
        rel = Path(vp.name)
    suffix = ".srt" if is_primary else f".{lang}.srt"
    dest = Path(SRT_PATH) / rel.with_suffix(suffix)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return dest


# Sentences that Whisper "hallucinates" in excerpts without speech (they come from the
# subtitle credits in the training data). A segment that is only that is discarded.
_WHISPER_HALLUCINATION_RE = re.compile(
    r"^\W*(legendas?\s+(pela|por)\s+.*|legendado\s+por\s+.*|.*amara\.org.*|"
    r"obrigad[oa]s?\s+por\s+assistir\W*|inscreva-se\s+no\s+canal.*|"
    r"thanks?\s+(you\s+)?for\s+watching\W*|subtitles?\s+by\s+.*|"
    r"subt[ií]tulos?\s+(realizados\s+)?por\s+.*|gracias\s+por\s+ver\W*|"
    r"tchau,?\s+tchau\W*|♪+|\[?m[uú]sica\]?)\W*$",
    re.IGNORECASE,
)


def is_whisper_hallucination(text: str | None) -> bool:
    return bool(text) and bool(_WHISPER_HALLUCINATION_RE.match(text.strip()))


def has_audio_stream(video_path: str) -> bool:
    """True if the file has at least one audio track (product/catalog
    videos are often silent). When in doubt (ffprobe failed), assumes it has."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
             "-of", "csv=p=0", video_path],
            capture_output=True, timeout=60,
        )
        return r.returncode != 0 or bool(r.stdout.strip())
    except Exception:
        return True


def transcribe_audio(video_path: str, lang: str) -> str | None:
    whisper_lang = WHISPER_LANG_MAP.get(lang, "pt")
    url = f"{WHISPER_URL}/asr?output=srt&language={whisper_lang}&task=transcribe"
    if WHISPER_VAD:
        url += "&vad_filter=true"

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = tmp.name

    try:
        result = subprocess.run([
            "ffmpeg", "-y", "-i", video_path,
            "-vn", "-acodec", "pcm_s16le",
            "-ar", "16000", "-ac", "1",
            wav_path,
        ], capture_output=True, timeout=300)
        if result.returncode != 0:
            # The start of stderr is just the version banner; the real error is at the end.
            raise RuntimeError(f"ffmpeg áudio falhou: {result.stderr.decode(errors='replace').strip()[-300:]}")

        with open(wav_path, "rb") as f:
            r = requests.post(
                url,
                files={"audio_file": (Path(video_path).stem + ".wav", f, "audio/wav")},
                timeout=1800,
            )
        if r.status_code == 200:
            return r.text
        raise RuntimeError(f"Whisper retornou HTTP {r.status_code}")
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


_token_step: int | None = None      # running step: the model tokens are added to it


def _count_tokens(body: dict) -> None:
    prompt, completion = int(body.get("prompt_eval_count") or 0), int(body.get("eval_count") or 0)
    if _token_step and (prompt or completion):
        add_step_tokens(_token_step, prompt, completion)


def ollama_translate_batch(texts: list[str], source_lang: str, target_lang: str) -> list[str]:
    """Translate a small batch of strings using local Ollama, preserving order."""
    src_label = LANG_LABELS.get(source_lang, source_lang)
    tgt_label = LANG_LABELS.get(target_lang, target_lang)
    numbered = "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))
    prompt = (
        f"Traduza as linhas abaixo de {src_label} para {tgt_label}. "
        f"Mantenha EXATAMENTE o formato '[indice] tradução' em cada linha, sem comentários extras.\n\n"
        f"{numbered}"
    )
    payload = {
        "model": OLLAMA_TRANSLATE_MODEL,
        "prompt": prompt,
        "stream": False,
    }
    r = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=180)
    r.raise_for_status()
    _count_tokens(r.json())
    raw = r.json().get("response", "").strip()

    translated = list(texts)
    for line in raw.splitlines():
        m = re.match(r"^\s*\[(\d+)\]\s*(.+)$", line.strip())
        if m:
            idx = int(m.group(1))
            # A model refusal in place of the translation: keep the original text
            # (unless the original itself is already a sentence of that kind).
            if 0 <= idx < len(translated) and (not is_refusal(m.group(2)) or is_refusal(texts[idx])):
                translated[idx] = m.group(2).strip()
    return translated


def run_subtitle_step(job: dict, step: dict, lang: str, sub_index, worker_id: str) -> None:
    check_interrupt(job["id"])
    source_video = job.get("play_path") or job["raw_path"]
    if not Path(source_video).exists():
        source_video = job["raw_path"]

    srt_dest = _srt_dest_for_video(source_video, lang, is_primary=True)
    update_step(step["id"], progress_pct=15.0)
    update_heartbeat(job["id"], worker_id)

    if not has_audio_stream(source_video):
        # Silent video (common for product videos): no subtitles, but the scenes carry on.
        print(f"🔇 No audio track in {Path(source_video).name}; subtitles skipped.", flush=True)
        update_step(step["id"], status="skipped", progress_pct=100.0, checkpoint={"reason": "no_audio"})
        return

    srt_text = transcribe_audio(source_video, lang)
    check_interrupt(job["id"])

    segments = [s for s in parse_srt(srt_text or "") if not is_whisper_hallucination(s["text"])]
    if not segments:
        # Has audio, but no recognizable speech (only music/noise).
        update_step(step["id"], status="skipped", progress_pct=100.0,
                    checkpoint={"segments": 0, "reason": "no_speech"})
        return

    srt_text = build_srt(segments)
    srt_dest.write_text(srt_text, encoding="utf-8")
    update_step(step["id"], progress_pct=80.0)

    if segments:
        docs = []
        texts = [seg["text"] for seg in segments]
        for i, seg in enumerate(segments):
            docs.append({
                "id":         f"{file_id(source_video)}_{lang}_{i}",
                "video_path": source_video,
                "video_name": job["video_name"],
                "folder":     job["video_folder"],
                "srt_path":   str(srt_dest),
                "lang":       lang,
                "start":      seg["start"],
                "end":        seg["end"],
                "timestamp":  format_timestamp(seg["start"]),
                "text":       seg["text"],
                "context":    build_context(texts, i),
            })
        index_documents(sub_index, docs, job_id=job["id"])

    update_step(
        step["id"],
        status="completed",
        progress_pct=100.0,
        checkpoint={"segments": len(segments), "srt_path": str(srt_dest)},
    )


def run_translate_sub_step(job: dict, step: dict, target_lang: str, sub_index, worker_id: str) -> None:
    primary_lang = job["options"].get("primary_lang", "pt-BR")
    source_video = job.get("play_path") or job["raw_path"]
    primary_srt = _srt_dest_for_video(source_video, primary_lang, is_primary=True)
    if not primary_srt.exists():
        update_step(step["id"], status="skipped", progress_pct=100.0)
        return

    segments = parse_srt(primary_srt.read_text(encoding="utf-8"))
    if not segments:
        update_step(step["id"], status="skipped", progress_pct=100.0)
        return

    ckpt = step.get("checkpoint") or {}
    translated_texts: list[str] = list(ckpt.get("translated_texts") or [])
    start_idx = len(translated_texts)
    batch_size = 10

    for i in range(start_idx, len(segments), batch_size):
        check_interrupt(job["id"])
        update_heartbeat(job["id"], worker_id)
        batch = [s["text"] for s in segments[i : i + batch_size]]
        out = ollama_translate_batch(batch, primary_lang, target_lang)
        translated_texts.extend(out)
        pct = min(99.0, len(translated_texts) / len(segments) * 100.0)
        update_step(
            step["id"],
            progress_pct=pct,
            checkpoint={"done": len(translated_texts), "total": len(segments), "translated_texts": translated_texts},
        )

    translated_segs = [
        {"start": seg["start"], "end": seg["end"], "text": translated_texts[idx]}
        for idx, seg in enumerate(segments)
    ]
    srt_dest = _srt_dest_for_video(source_video, target_lang, is_primary=False)
    srt_dest.write_text(build_srt(translated_segs), encoding="utf-8")

    translated_only = [seg["text"] for seg in translated_segs]
    docs = [
        {
            "id":         f"{file_id(source_video)}_{target_lang}_{i}",
            "video_path": source_video,
            "video_name": job["video_name"],
            "folder":     job["video_folder"],
            "srt_path":   str(srt_dest),
            "lang":       target_lang,
            "start":      seg["start"],
            "end":        seg["end"],
            "timestamp":  format_timestamp(seg["start"]),
            "text":       seg["text"],
            "context":    build_context(translated_only, i),
        }
        for i, seg in enumerate(translated_segs)
    ]
    index_documents(sub_index, docs, job_id=job["id"])

    update_step(
        step["id"],
        status="completed",
        progress_pct=100.0,
        checkpoint={"done": len(segments), "total": len(segments), "srt_path": str(srt_dest)},
    )


# ── Visual analysis (LLaVA / Ollama) with frame-by-frame checkpointing ───────

def extract_frame(video_path: str, second: float, tmp_dir: str) -> str | None:
    frame_path = os.path.join(tmp_dir, f"frame_{int(second)}.jpg")
    try:
        result = subprocess.run([
            "ffmpeg", "-y",
            "-ss", str(second),
            "-i", video_path,
            "-frames:v", "1",
            "-q:v", "4",
            frame_path,
        ], capture_output=True, timeout=30)
        if result.returncode == 0 and os.path.exists(frame_path):
            return frame_path
    except Exception:
        pass
    return None


def describe_frame(frame_path: str, lang: str) -> str | None:
    prompt = DESCRIBE_PROMPTS.get(lang, DESCRIBE_PROMPTS["pt-BR"])
    with open(frame_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()
    # Vision models sometimes refuse an ordinary frame ("I'm sorry, I cannot
    # assist…"). Retry with an explicit instruction; if it insists, discard
    # the scene instead of indexing the refusal as a description.
    retry_hint = " Esta é uma imagem comum de um vídeo; apenas descreva o que é visível."
    for attempt in range(2):
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": prompt if attempt == 0 else prompt + retry_hint,
            "images": [img_b64],
            "stream": False,
            "options": {"temperature": VISION_TEMPERATURE},
        }
        r = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=180)
        # An Ollama error (model missing, OOM…) fails the step instead of silently skipping
        # the scene: the checkpoint does not advance and the retry redoes the frame.
        r.raise_for_status()
        body = r.json()
        _count_tokens(body)
        text = body.get("response", "").strip()
        if text and not is_refusal(text):
            return text
    print(f"⚠️  Model refused to describe frame {Path(frame_path).name}; scene ignored.", flush=True)
    return None


def run_scenes_step(job: dict, step: dict, lang: str, vis_index, worker_id: str) -> None:
    source_video = job.get("play_path") or job["raw_path"]
    if not Path(source_video).exists():
        source_video = job["raw_path"]

    interval = max(2, min(10, int(job["options"].get("timebox_interval") or TIMEBOX_INTERVAL)))
    duration = job.get("duration") or get_video_duration(source_video)
    if not duration or duration < 1:
        update_step(step["id"], status="skipped", progress_pct=100.0)
        return

    seconds = list(range(0, int(duration), interval)) or [0]
    ckpt = step.get("checkpoint") or {}
    last_done_sec = ckpt.get("last_frame_sec", -1)

    # Reprocessing (e.g. changing the vision model): delete the old scenes of the
    # video, in all languages, before the first frame. Otherwise there would be leftover
    # scenes at seconds that the new interval does not rewrite. Only at the start: a retry
    # with a checkpoint does not delete what has already been redone.
    if job["options"].get("replace_scenes") and last_done_sec < 0:
        escaped = source_video.replace("\\", "\\\\").replace('"', '\\"')
        index_documents(vis_index, f'video_path = "{escaped}"', op="delete_filter", job_id=job["id"])

    # Pending batch: the checkpoint only advances after the batch has been written
    # successfully, so a retry redoes at most SCENES_FLUSH_EVERY frames.
    pending: list[dict] = []
    pending_frames = 0

    def flush(idx: int, sec: int) -> None:
        nonlocal pending, pending_frames
        index_documents(vis_index, pending, job_id=job["id"])
        update_step(
            step["id"],
            progress_pct=min(99.5, (idx + 1) / len(seconds) * 100.0),
            checkpoint={"last_frame_sec": sec, "done": idx + 1, "total": len(seconds)},
        )
        pending, pending_frames = [], 0

    with tempfile.TemporaryDirectory() as tmp_dir:
        idx = sec = None
        for idx, sec in enumerate(seconds):
            if sec <= last_done_sec:
                continue
            check_interrupt(job["id"])
            update_heartbeat(job["id"], worker_id)

            frame_path = extract_frame(source_video, float(sec), tmp_dir)
            if frame_path:
                description = describe_frame(frame_path, lang)
                if description:
                    end_sec = min(sec + interval, duration)
                    pending.append({
                        "id":          f"scene_{file_id(source_video)}_{lang}_{sec}",
                        "video_path":  source_video,
                        "video_name":  job["video_name"],
                        "folder":      job["video_folder"],
                        "lang":        lang,
                        "start":       float(sec),
                        "end":         float(end_sec),
                        "timestamp":   format_timestamp(float(sec)),
                        "description": description,
                    })
                if os.path.exists(frame_path):
                    os.remove(frame_path)

            pending_frames += 1
            if pending_frames >= SCENES_FLUSH_EVERY:
                flush(idx, sec)
            else:
                update_step(step["id"], progress_pct=min(99.5, (idx + 1) / len(seconds) * 100.0))
        if pending_frames:
            flush(idx, sec)

    update_step(
        step["id"],
        status="completed",
        progress_pct=100.0,
        checkpoint={"last_frame_sec": seconds[-1], "done": len(seconds), "total": len(seconds)},
    )


def run_translate_scenes_step(job: dict, step: dict, target_lang: str, vis_index, worker_id: str) -> None:
    primary_lang = job["options"].get("primary_lang", "pt-BR")
    source_video = job.get("play_path") or job["raw_path"]
    escaped = source_video.replace("\\", "\\\\").replace('"', '\\"')
    res = vis_index.search(
        "",
        {
            "filter": f'video_path = "{escaped}" AND lang = "{primary_lang}"',
            "sort": ["start:asc"],
            "limit": 10000,
        },
    )
    hits = res.get("hits", [])
    if not hits:
        update_step(step["id"], status="skipped", progress_pct=100.0)
        return

    ckpt = step.get("checkpoint") or {}
    start_idx = int(ckpt.get("done", 0))
    batch_size = 10

    for i in range(start_idx, len(hits), batch_size):
        check_interrupt(job["id"])
        update_heartbeat(job["id"], worker_id)
        batch_hits = hits[i : i + batch_size]
        translated = ollama_translate_batch(
            [h["description"] for h in batch_hits],
            primary_lang,
            target_lang,
        )
        docs = []
        for h, desc in zip(batch_hits, translated):
            docs.append({
                "id":          f"scene_{file_id(source_video)}_{target_lang}_{int(h['start'])}",
                "video_path":  source_video,
                "video_name":  job["video_name"],
                "folder":      job["video_folder"],
                "lang":        target_lang,
                "start":       h["start"],
                "end":         h["end"],
                "timestamp":   h["timestamp"],
                "description": desc,
            })
        index_documents(vis_index, docs, job_id=job["id"])
        done = min(len(hits), i + batch_size)
        update_step(
            step["id"],
            progress_pct=min(99.5, done / len(hits) * 100.0),
            checkpoint={"done": done, "total": len(hits)},
        )

    update_step(
        step["id"],
        status="completed",
        progress_pct=100.0,
        checkpoint={"done": len(hits), "total": len(hits)},
    )


# ── Job Runner ───────────────────────────────────────────────────────────────

def execute_job(job: dict, sub_index, vis_index, worker_id: str) -> None:
    job_id = job["id"]
    print(f"\n🎬 Running job #{job_id} — {job['video_name']} (priority {job['priority']})", flush=True)

    global _token_step
    failures: list[str] = []
    try:
        for step in job["steps"]:
            if step["status"] in ("completed", "skipped"):
                continue
            check_interrupt(job_id)
            update_step(step["id"], status="running")
            step["status"] = "running"
            _token_step = step["id"]

            stype = step["step_type"]
            kind, _, arg = stype.partition(":")
            print(f"   ▶ Step: {step['label']} ({stype})", flush=True)

            if kind in ("transcode", "convert", "conv"):
                try:
                    if kind == "conv":
                        run_conv_step(job, step, arg, worker_id)
                    elif kind == "convert":
                        run_convert_step(job, step, int(arg), worker_id)
                    else:
                        run_transcode_step(job, step, arg, worker_id)
                except JobInterrupted:
                    raise
                except Exception as exc:      # a conversion with an error does not stop the others or the indexing
                    print(f"⚠️  {step['label']}: {exc}", flush=True)
                    update_step(step["id"], status="failed", error_message=str(exc))
                    step["status"] = "failed"
                    failures.append(str(exc))
                    continue
            elif kind == "subtitle":
                run_subtitle_step(job, step, arg, sub_index, worker_id)
            elif kind == "translate_sub":
                run_translate_sub_step(job, step, arg, sub_index, worker_id)
            elif kind == "scenes":
                run_scenes_step(job, step, arg, vis_index, worker_id)
            elif kind == "speakers":
                run_speakers_step(job, step, worker_id)
            elif kind == "edit":
                run_edit_step(job, step, arg, worker_id)
            elif kind == "translate_scenes":
                run_translate_scenes_step(job, step, arg, vis_index, worker_id)
            else:
                update_step(step["id"], status="skipped", progress_pct=100.0)
            step["status"] = "completed"

        if failures:
            finalize_job(job_id, "failed", error_message=" | ".join(failures)[:1000])
            print(f"⚠️  Job #{job_id}: {len(failures)} conversion(s) failed; the rest was completed.", flush=True)
            return
        finalize_job(job_id, "completed")
        print(f"✅ Job #{job_id} done!", flush=True)
    except JobInterrupted as intr:
        finalize_job(job_id, intr.reason)
        print(f"⏸️  Job #{job_id} interrupted ({intr.reason}) with checkpoint saved.", flush=True)
    except Exception as exc:
        print(f"❌ Error in job #{job_id}: {exc}", flush=True)
        # Mark currently running step as failed
        for s in job["steps"]:
            if s["status"] == "running":
                update_step(s["id"], status="failed", error_message=str(exc))
        finalize_job(job_id, "failed", error_message=str(exc))


# ── Legacy one-shot directory scan helper ────────────────────────────────────

def enqueue_existing_videos() -> int:
    inbox_subdir = get_setting("inbox_subdir", "_inbox")
    scan_root = os.path.join(VIDEOS_PATH, SCAN_SUBDIR) if SCAN_SUBDIR else VIDEOS_PATH
    count = 0
    generated = {f["path"] for f in list_video_files()}      # conversions are not new videos
    for dirpath, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in (inbox_subdir, "CONVERTED")]
        for f in sorted(filenames):
            if Path(f).suffix.lower() not in VIDEO_EXTS:
                continue
            full = os.path.join(dirpath, f)
            if str(Path(full).resolve()) in generated or get_video_by_path(full):
                continue
            rel = os.path.relpath(full, VIDEOS_PATH)
            folder = str(Path(rel).parent)
            vid = upsert_video(
                raw_path=full,
                play_path=full,
                folder=folder,
                name=Path(full).stem,
                duration=get_video_duration(full),
                size_bytes=os.path.getsize(full),
            )
            create_job(
                video_id=vid["id"],
                created_by=None,
                options={
                    "primary_lang": get_setting("default_language", "pt-BR"),
                    "extra_langs": [],
                    "generate_subtitles": True,
                    "generate_scenes": True,
                    "timebox_interval": int(get_setting("default_timebox_interval", "10")),
                    "resolutions": [],
                },
                priority=5,
            )
            count += 1
    return count


# ── Main loop ────────────────────────────────────────────────────────────────

def _scene_seconds(project_id: int, scene_id: str) -> int:
    project = get_create_item_data(project_id)
    return next((s["seconds"] for s in project.get("scenes", []) if s["id"] == scene_id), 5)


def _assemble_video(img: dict, started: float) -> None:
    """Assembles the project MP4 from what was approved (does not use the image service)."""
    spec = json.loads(img["prompt"])

    def path_of(image_id):
        ref = get_create_image(image_id) if image_id else None
        if image_id and (not ref or not ref["file"]):
            raise video.VideoError("reference_missing")
        return imagegen.folder(ref["item_id"]) / ref["file"] if ref else None

    for scene in spec["scenes"]:
        scene["clip"], scene["image"] = path_of(scene["clip"]), path_of(scene["image"])
    name = f"{img['id']}.mp4"
    music = video.music_file(imagegen.folder(img["item_id"])) if spec.get("music") else None
    if spec.get("music") and not music:
        raise video.VideoError("music_missing")
    video.assemble(spec, imagegen.folder(img["item_id"]) / name, music)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"🎬 Video {img['id']} assembled in {time.monotonic() - started:.0f}s", flush=True)


def _assemble_audiobook(img: dict, started: float) -> None:
    """Narrates the chapters in the tts service and writes the M4B or MP3."""
    spec = json.loads(img["prompt"])
    ref = get_create_image(spec["cover"]) if spec["cover"] else None
    cover = imagegen.folder(ref["item_id"]) / ref["file"] if ref and ref["file"] else None
    name = f"{img['id']}.{spec['format']}"
    video.audiobook(spec, imagegen.folder(img["item_id"]) / name, cover)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"🎧 Audiobook {img['id']} in {time.monotonic() - started:.0f}s", flush=True)


def _cut_archive_clip(img: dict, started: float) -> None:
    """Excerpt of an archive video requested in the Create area (no GPU)."""
    source = get_video_by_id(img["source_video_id"]) if img["source_video_id"] else None
    src = source and next((p for p in (source.get("raw_path"), source.get("play_path")) if p and os.path.isfile(p)), None)
    if not src:
        raise video.VideoError("source_missing")
    name = f"{img['id']}.mp4"
    video.cut_clip(src, img["source_start"], img["source_end"], imagegen.folder(img["item_id"]) / name)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"✂️  Excerpt {img['id']} from the archive in {time.monotonic() - started:.0f}s", flush=True)


def _upscale_image(img: dict, started: float) -> None:
    """Upscale of a project image. Lanczos happens here; the models run in the `upscaler` service,
    which only sees VIDEOS_PATH/.edits."""
    base = get_create_image(img["refs"][0]) if img["refs"] else None
    if not base or not base["file"]:
        raise imagegen.ImageError("reference_missing")
    src = imagegen.folder(base["item_id"]) / base["file"]
    name = f"{img['id']}.png"
    out = imagegen.folder(img["item_id"]) / name
    size = (img["width"], img["height"])
    if not upscaling.ENGINES[img["engine"]].get("service"):
        video.convert_image(str(src), out, size)
    else:
        imagegen.free_memory()          # frees the card for the upscaling model
        imagegen.unload_ollama()
        work = Path(VIDEOS_PATH) / ".edits" / f"create-{img['id']}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            source, big = work / f"in{src.suffix}", work / "out.png"
            shutil.copyfile(src, source)
            try:
                run_id = upscaling.call("POST", "/run", {"engine": img["engine"], "src": str(source),
                                                          "dst": str(big), "side": min(size)})["id"]
                deadline = time.monotonic() + 1800
                state = {"status": "running"}
                while state["status"] == "running" and time.monotonic() < deadline:
                    time.sleep(UPSCALE_POLL)
                    state = upscaling.call("GET", f"/run/{run_id}")
            except OSError:
                raise imagegen.ImageError("upscaler_unavailable")
            if state["status"] != "done" or not big.is_file():
                raise imagegen.ImageError(f"upscale_failed: {state.get('error') or state['status']}")
            video.convert_image(str(big), out, size)     # exact size, whatever the model scale
        finally:
            shutil.rmtree(work, ignore_errors=True)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"🔍 Image {img['id']} upscaled ({img['engine']}) in {time.monotonic() - started:.0f}s", flush=True)


def run_next_image() -> bool:
    """Generates the next image of the Create tab. Shares the loop with the videos: one GPU task at a time."""
    if count_running_jobs():
        return False
    img = claim_create_image()
    if not img:
        return False
    started = time.monotonic()
    try:
        if img["engine"] == "archive":
            _cut_archive_clip(img, started)
            return True
        if img["target"] == "video":
            _assemble_video(img, started)
            return True
        if img["target"] == "audiobook":
            _assemble_audiobook(img, started)
            return True
        if img["view"] == "upscale":
            _upscale_image(img, started)
            return True
        refs = []
        for rid in img["refs"]:
            ref = get_create_image(rid)
            if not ref or not ref["file"]:
                raise imagegen.ImageError("reference_missing")
            refs.append(imagegen.folder(ref["item_id"]) / ref["file"])
        imagegen.last_usage = (0, 0)
        prompt = imagegen.translate(img["prompt"])
        add_create_image_tokens(img["id"], *imagegen.last_usage)
        imagegen.unload_ollama()        # the translator leaves VRAM before the image model comes in
        frames = 0
        if img["target"] == "clip":
            frames = imagegen.clip_frames(_scene_seconds(img["item_id"], img["scene_id"]))
        data = imagegen.generate(img["engine"], prompt, refs, (img["width"], img["height"]), img["seed"],
                                 frames=frames)
        out = imagegen.folder(img["item_id"])
        out.mkdir(parents=True, exist_ok=True)
        name = f"{img['id']}.{'mp4' if img['target'] == 'clip' else 'png'}"
        (out / name).write_bytes(data)
        finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1), prompt=prompt)
        print(f"🖼️  Image {img['id']} ({img['engine']}) in {time.monotonic() - started:.0f}s", flush=True)
    except Exception as e:          # an image with an error never brings the worker down
        finish_create_image(img["id"], error=str(e) or e.__class__.__name__)
        print(f"⚠️  Image {img['id']} failed: {e}", flush=True)
    return True


def _tech_loop() -> None:
    """Technical data in parallel with the jobs: uses no GPU and does not wait for a transcription to finish."""
    while True:
        try:
            derived.sync(VIDEOS_PATH)        # audio extracted before it existed as items
            tech.scan()
            webcopy.sweep()                  # MPEG-2, H.265 etc. get an MP4 that the browser can open
        except Exception as e:
            print(f"⚠️ Technical data: {e}", flush=True)
        time.sleep(TECH_SCAN_SECONDS)


def _quality_loop() -> None:
    """Loudness and waveform, one file at a time, without getting in the queue's way: uses only CPU."""
    while True:
        try:
            audio_quality.scan()
        except Exception as e:
            print(f"⚠️ Audio quality: {e}", flush=True)
        time.sleep(TECH_SCAN_SECONDS)


def main():
    parser = argparse.ArgumentParser(description="VidFind persistent pipeline worker")
    parser.add_argument("--scan-once", action="store_true", help="Enfileira vídeos ainda não catalogados em VIDEOS_PATH e processa a fila uma vez")
    args = parser.parse_args()

    init_db()
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    detect_nvidia()
    threading.Thread(target=_tech_loop, daemon=True).start()
    threading.Thread(target=_quality_loop, daemon=True).start()

    wait_for_service(f"{MEILI_URL}/health", "Meilisearch")
    wait_for_service(f"{WHISPER_URL}/", "Whisper", retries=5, delay=2)
    wait_for_service(f"{OLLAMA_URL}/api/tags", "Ollama", retries=5, delay=2)

    client = meilisearch.Client(MEILI_URL, MEILI_KEY)
    sub_index, vis_index = setup_indexes(client)

    recovered = recover_stale_jobs(stale_seconds=90)
    if recovered:
        print(f"🔄 {recovered} job(s) recovered after restart/power cut.", flush=True)

    if args.scan_once:
        added = enqueue_existing_videos()
        print(f"📂 Initial scan: {added} video(s) queued.", flush=True)

    requeue_running_images()
    images_loaded = False

    print(f"🚀 Worker '{worker_id}' ready and waiting for jobs in the queue...", flush=True)
    last_recovery_check = time.monotonic()

    while True:
        now = time.monotonic()
        if now - last_recovery_check >= 30:
            recover_stale_jobs(stale_seconds=90)
            last_recovery_check = now

        try:
            max_conc = int(get_setting("max_concurrent_jobs", os.environ.get("MAX_CONCURRENT_JOBS", "1")))
        except ValueError:
            max_conc = 1

        # images first: they are short and someone is looking at the screen
        if run_next_image():
            images_loaded = True
            continue
        if images_loaded:
            imagegen.free_memory()
            images_loaded = False

        job = claim_next_job(worker_id, max_concurrent=max(1, max_conc))
        if job:
            execute_job(job, sub_index, vis_index, worker_id)
        else:
            if args.scan_once:
                print("🏁 Queue empty (--scan-once done).", flush=True)
                break
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
