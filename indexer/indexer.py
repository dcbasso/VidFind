#!/usr/bin/env python3
# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""
Worker persistente da pipeline de processamento do VidFind v3.0.
- Consome fila priorizada em SQLite (WAL) com claim atômico (pronto para N workers)
- Recupera automaticamente jobs interrompidos por queda de energia (heartbeat)
- Suporta pause, resume e cancel preservando checkpoints por etapa/frame
- Executa:
  1. Transcodificação FFmpeg (720p / 1080p / 4k) com progresso real
  2. Legendas Whisper no idioma principal (pt-BR, en, es)
  3. Tradução de legendas via Ollama para idiomas adicionais
  4. Descrição visual de cenas (LLaVA/Ollama) com intervalo configurável (2s–10s) e checkpoint frame a frame
  5. Tradução de cenas via Ollama para idiomas adicionais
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
# Whisper: filtro de voz (VAD) corta trechos sem fala (música, ruído), onde o
# modelo tende a inventar frases. Só vale para ASR_ENGINE=faster_whisper.
WHISPER_VAD            = os.environ.get("WHISPER_VAD", "true").strip().lower() in ("1", "true", "yes")
# Temperatura baixa reduz alucinação na descrição de cenas.
VISION_TEMPERATURE     = float(os.environ.get("OLLAMA_VISION_TEMPERATURE", "0.1"))
OLLAMA_TRANSLATE_MODEL = os.environ.get("OLLAMA_TRANSLATE_MODEL", "") or OLLAMA_MODEL
TIMEBOX_INTERVAL       = int(os.environ.get("TIMEBOX_INTERVAL", "10"))
# Busca semântica: modelo de embeddings servido pelo Ollama (vazio = desativada).
# O Meilisearch chama o Ollama diretamente para gerar os vetores dos documentos.
OLLAMA_EMBED_MODEL     = os.environ.get("OLLAMA_EMBED_MODEL", "paraphrase-multilingual").strip()
EMBEDDER_NAME          = "default"
# Segmentos de legenda curtos ("clientes.") geram vetores genéricos. Para o
# embedding, cada segmento é vetorizado junto com os vizinhos até este tamanho.
CONTEXT_MIN_CHARS      = int(os.environ.get("EMBED_CONTEXT_MIN_CHARS", "200"))
CONTEXT_MAX_RADIUS     = 2
MAINTENANCE_VERSION    = "1"
INDEX_NAME             = "videos"
SCENES_INDEX           = "video_scenes"
POLL_SECONDS           = float(os.environ.get("WORKER_POLL_SECONDS", "3"))
TECH_SCAN_SECONDS      = 15
# Gravação no Meilisearch: com embedder configurado, cada task depende do Ollama
# para gerar os vetores. Esperamos a task e tentamos de novo antes de falhar.
INDEX_TASK_TIMEOUT_S   = int(os.environ.get("INDEX_TASK_TIMEOUT", "900"))
INDEX_WRITE_RETRIES    = int(os.environ.get("INDEX_WRITE_RETRIES", "3"))
INDEX_RETRY_BACKOFF_S  = float(os.environ.get("INDEX_RETRY_BACKOFF", "5"))
# Cenas: grava em lote a cada N frames (o checkpoint acompanha o lote).
SCENES_FLUSH_EVERY     = max(1, int(os.environ.get("SCENES_FLUSH_EVERY", "10")))

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".mxf", ".mpg", ".mpeg", ".vob", ".ts", ".m2ts", ".mts", ".avi"}

NVIDIA: dict = {"available": False, "codecs": []}      # preenchido pelo teste na partida

RES_HEIGHTS = {
    "720p": 720,
    "1080p": 1080,
    "4k": 2160,
}

# Prompt restritivo: modelos de visão tendem a "completar" a cena com objetos e
# finalidades que não existem (ex.: escritório com estante numa cozinha).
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
    print(f"⏳ Aguardando {name}...", flush=True)
    for i in range(retries):
        try:
            r = requests.get(url, timeout=3)
            if r.status_code < 500:
                print(f"✅ {name} disponível.", flush=True)
                return True
        except Exception:
            pass
        print(f"   {name} tentativa {i+1}/{retries}...", flush=True)
        time.sleep(delay)
    print(f"⚠️  {name} não respondeu agora — o worker tentará novamente quando houver jobs.", flush=True)
    return False


# ── Embedding context & LLM refusal detection ───────────────────────────────

def build_context(texts: list[str], i: int) -> str:
    """Texto do segmento i acrescido dos vizinhos (ordem cronológica) até
    CONTEXT_MIN_CHARS ou CONTEXT_MAX_RADIUS segmentos de cada lado."""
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
    """Resposta de recusa do LLM ("I'm sorry, I cannot assist…") em pt/en/es.
    Só olha o início da resposta: recusas vêm logo na primeira frase."""
    return bool(text) and bool(_REFUSAL_RE.search(text.strip()[:120]))


# ── Meilisearch setup ────────────────────────────────────────────────────────

class IndexWriteError(RuntimeError):
    """Gravação no Meilisearch falhou mesmo após as novas tentativas."""


def _task_field(task, name: str):
    return task.get(name) if isinstance(task, dict) else getattr(task, name, None)


def ollama_reachable() -> bool:
    try:
        return requests.get(f"{OLLAMA_URL}/api/tags", timeout=5).status_code == 200
    except Exception:
        return False


def index_documents(index, docs, op: str = "add", job_id: int | None = None) -> None:
    """Envia documentos ao Meilisearch, espera a task e confere o status.

    `op`: add | update | delete (`docs` = lista de IDs) | delete_filter (`docs` = filtro).
    Falha → novas tentativas com backoff; se persistir, levanta IndexWriteError
    para o step terminar em erro (o job vai para a fila com retry). Os IDs são
    determinísticos, então regravar o mesmo lote é idempotente."""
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
            # O Meilisearch já tenta o embedding por ~9 min antes de falhar a
            # task; se o Ollama segue fora, novas tentativas só travam a fila.
            if "embed" in (msg or "").lower() and not ollama_reachable():
                raise IndexWriteError(
                    f"Ollama indisponível: falha ao gerar embeddings de {count} documento(s) "
                    f"no índice '{getattr(index, 'uid', '?')}' ({last_err}). Religue o Ollama e use 'tentar de novo'."
                )
        except IndexWriteError:
            raise
        except Exception as e:  # rede, timeout da task, etc.
            last_err = f"{type(e).__name__}: {e}"
        tag = f"job #{job_id} " if job_id else ""
        print(f"⚠️  {tag}gravação no índice '{getattr(index, 'uid', '?')}' falhou "
              f"(tentativa {attempt}/{INDEX_WRITE_RETRIES}): {last_err}", flush=True)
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
    print(f"✅ Índices '{INDEX_NAME}' e '{SCENES_INDEX}' configurados.", flush=True)
    run_index_maintenance(sub_index, vis_index)
    setup_embedders(client, sub_index, vis_index)
    return sub_index, vis_index


# ── Semantic search (embeddings) ─────────────────────────────────────────────

def ensure_ollama_model(model: str) -> bool:
    """Baixa o modelo no Ollama se ainda não existir (pull é idempotente)."""
    try:
        tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=10).json().get("models", [])
        names = {m.get("name", "") for m in tags}
        if model in names or f"{model}:latest" in names:
            return True
        print(f"⬇️  Baixando modelo de embeddings '{model}' no Ollama...", flush=True)
        r = requests.post(f"{OLLAMA_URL}/api/pull", json={"model": model, "stream": False}, timeout=3600)
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"⚠️  Não foi possível preparar o modelo '{model}' no Ollama: {e}", flush=True)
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
    """Manutenção única (versionada) do acervo já indexado:
    - preenche `context` das legendas (embedding com vizinhos);
    - remove cenas gravadas com recusa do LLM.
    Só atualiza documentos que mudam; não reprocessa vídeos."""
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

        # Só marca a versão depois que todas as tasks terminaram com sucesso.
        set_setting("index_maintenance_version", MAINTENANCE_VERSION)
        print(
            f"🧹 Manutenção do índice: {len(updates)} legenda(s) com contexto, "
            f"{len(bad)} cena(s) com recusa do LLM removida(s).",
            flush=True,
        )
    except Exception as e:
        print(f"⚠️  Manutenção do índice falhou (tenta de novo no próximo início): {e}", flush=True)


def setup_embedders(client: meilisearch.Client, sub_index, vis_index) -> None:
    """Configura o embedder nos dois índices.

    Ao receber o embedder, o Meilisearch gera em background os vetores de TODOS
    os documentos já indexados — vídeos antigos não precisam ser reprocessados.
    Reenviar a mesma configuração não dispara nova vetorização.
    """
    if not OLLAMA_EMBED_MODEL:
        print("ℹ️  Busca semântica desativada (OLLAMA_EMBED_MODEL vazio).", flush=True)
        return
    if not ensure_ollama_model(OLLAMA_EMBED_MODEL):
        print("⚠️  Busca semântica indisponível; a busca por palavra-chave segue normal.", flush=True)
        return
    try:
        tasks = [
            sub_index.update_settings({"embedders": _embedder_settings(
                "{% if doc.context %}{{doc.context}}{% else %}{{doc.text}}{% endif %}"
            )}),
            vis_index.update_settings({"embedders": _embedder_settings("{{doc.description}}")}),
        ]
        # Não espera a vetorização terminar: em acervos grandes pode levar horas
        # e o worker deve seguir processando a fila.
        print(
            f"🧠 Embedder '{OLLAMA_EMBED_MODEL}' configurado "
            f"(tasks {', '.join(str(t.task_uid) for t in tasks)}); vetorização em background.",
            flush=True,
        )
    except Exception as e:
        print(f"⚠️  Falha ao configurar embedder no Meilisearch: {e}", flush=True)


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
    """API antiga (`resolutions`): H.264 fixo em 4k/1080p/720p."""
    spec = {**conversion.DEFAULT_SPEC, "height": RES_HEIGHTS.get(res_token, 720)}
    out_path = _target_transcode_path(job["raw_path"], res_token)
    return _convert(job, step, conversion.effective(spec, None, None), out_path, res_token, worker_id)


def run_convert_step(job: dict, step: dict, index: int, worker_id: str) -> str | None:
    """Um perfil de conversão = uma etapa. A configuração vem da cópia guardada no job."""
    items = job["options"]["conversions"]
    item, raw_path = items[index], job["raw_path"]
    info = (probe_video(Path(raw_path)) or {}).get("video") or {}
    plans = []
    for c in items[: index + 1]:
        e = conversion.effective(c["spec"], info.get("height"), info.get("fps"))
        plans.append((e, _device_for(c["spec"].get("device", "auto"), e["codec"])[0]))
    eff, pref = plans[-1][0], item["spec"].get("device", "auto")
    if plans[-1] in plans[:-1]:      # ex.: 1080p e 4K de um original em 720p dariam o mesmo arquivo
        update_step(step["id"], status="skipped", progress_pct=100.0, checkpoint={"reason": "duplicate"})
        return None
    token = item["spec"].get("token")
    if token and pref == "auto" and (token == "720p" or eff["height"] == item["spec"]["height"]):
        out_path = _target_transcode_path(raw_path, token)
    else:
        folder = _target_transcode_path(raw_path, "CONVERTED").parent
        out_path = folder / conversion.output_name(Path(raw_path).stem, job["video_id"], item["name"], eff, pref)
    return _convert(job, step, eff, out_path, item["name"], worker_id, pref)


UPSCALE_POLL = 2.0        # segundos entre consultas ao serviço de upscaling


def detect_nvidia() -> None:
    NVIDIA.clear()
    NVIDIA.update(conversion.test_nvidia())
    set_setting("conversion_gpu", json.dumps(NVIDIA))
    set_setting("upscale_hardware", json.dumps(upscaling.detect_hardware()))
    print("🎞️  Conversão por GPU NVIDIA: " + (", ".join(NVIDIA["codecs"]) or f"indisponível ({NVIDIA['reason']})"), flush=True)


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
                print(f"⚠️  GPU falhou, refazendo na CPU: {exc}", flush=True)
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
                    except ValueError:      # "N/A" no começo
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
    """Troca o arquivo do player por uma versão H.264 leve (até 1080p), só antes da primeira indexação."""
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


# ── Edição por plano aprovado ────────────────────────────────────────────────

def _edit_ffmpeg(job: dict, step: dict, cmd: list[str], total: float, worker_id: str, lo: float, hi: float) -> None:
    """Roda um ffmpeg da edição; o progresso dele ocupa a faixa lo–hi da etapa."""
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
    """Pede a ampliação ao serviço `upscaler` e acompanha. Pausar ou cancelar o job cancela lá também."""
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
    """Executa um plano de edição JÁ APROVADO. O comando ffmpeg é montado por shared.edits a partir
    de um catálogo fechado; nada do que o modelo escreveu vira linha de comando. O original não é tocado."""
    from shared import edits

    row = get_edit_plan(int(plan_id_s), None)
    if not row or row["status"] != "approved":
        raise RuntimeError("plano de edição não aprovado")
    raw = job["raw_path"]
    src = raw if Path(raw).exists() else (job.get("play_path") or raw)
    if not Path(src).exists():
        raise RuntimeError("vídeo de origem não encontrado")
    duration = job.get("duration") or get_video_duration(src) or 0.0
    plan = edits.validate_plan(row["plan"], duration)     # revalida: a duração pode ter mudado desde o plano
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

    out_dir = Path(VIDEOS_PATH) / ".edits" / str(row["id"])     # pasta oculta: o scanner não reindexa
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(src).stem).strip("_")[:60] or "video"
    out_path = out_dir / f"{slug}_edit.mp4"
    if out_path.exists() and out_path.stat().st_size > 0:        # retomada: já ficou pronto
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
                print(f"⚠️  GPU falhou, refazendo na CPU: {exc}", flush=True)

    try:
        if up and upscaling.ENGINES[up["engine"]].get("service"):
            # 1) corta e recorta no tamanho original  2) a IA amplia  3) tamanho final, nitidez e legenda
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
    """Uma saída do conversor. O pedido é revalidado aqui; o original não muda."""
    row = get_conversion(int(conv_id_s))
    if not row:                                  # a pessoa excluiu antes de chegar a vez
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
        or tech.frame_timing(source).get("mode")            # ficha ainda sem a medida: mede agora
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
            print(f"⚠️  GPU falhou, refazendo na CPU: {exc}", flush=True)
            device = "cpu"
            encode(device, burn)
        # original que não decodifica deixa o ffmpeg sair com sucesso e um arquivo sem nada dentro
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
    """A legenda escolhida num .srt com caminho seguro para o filtro do ffmpeg."""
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
    """Saída só de áudio, de um item de áudio ou da faixa de um vídeo."""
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
    if not is_audio(source):                     # áudio tirado de vídeo vira item do acervo
        try:
            derived.sync(VIDEOS_PATH)
        except Exception as e:                   # a conversão está pronta; o laço da ficha tenta de novo
            print(f"⚠️ Item do áudio extraído: {e}", flush=True)


def run_speakers_step(job: dict, step: dict, worker_id: str) -> None:
    """Separa as vozes do original. Não mexe em legenda nem no índice."""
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


# Frases que o Whisper "alucina" em trechos sem fala (vêm dos créditos de
# legendas do treino). Segmento que é só isso é descartado.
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
    """True se o arquivo tem ao menos uma faixa de áudio (vídeos de produto/
    catálogo costumam ser mudos). Na dúvida (ffprobe falhou), assume que tem."""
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
            # O início do stderr é só o banner de versão; o erro real fica no fim.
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


_token_step: int | None = None      # etapa em execução: os tokens do modelo são somados nela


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
            # Recusa do modelo no lugar da tradução: mantém o texto original
            # (a menos que o próprio original já seja uma frase desse tipo).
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
        # Vídeo mudo (comum em vídeo de produto): sem legenda, mas as cenas seguem.
        print(f"🔇 Sem faixa de áudio em {Path(source_video).name}; legenda pulada.", flush=True)
        update_step(step["id"], status="skipped", progress_pct=100.0, checkpoint={"reason": "no_audio"})
        return

    srt_text = transcribe_audio(source_video, lang)
    check_interrupt(job["id"])

    segments = [s for s in parse_srt(srt_text or "") if not is_whisper_hallucination(s["text"])]
    if not segments:
        # Tem áudio, mas sem fala reconhecível (só música/ruído).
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
    # Modelos de visão às vezes recusam um frame comum ("I'm sorry, I cannot
    # assist…"). Tenta de novo com instrução explícita; se insistir, descarta
    # a cena em vez de indexar a recusa como descrição.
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
        # Erro do Ollama (modelo fora, OOM…) falha o step em vez de pular a cena
        # em silêncio: o checkpoint não avança e o retry refaz o frame.
        r.raise_for_status()
        body = r.json()
        _count_tokens(body)
        text = body.get("response", "").strip()
        if text and not is_refusal(text):
            return text
    print(f"⚠️  Modelo recusou descrever o frame {Path(frame_path).name}; cena ignorada.", flush=True)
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

    # Reprocessamento (ex.: troca do modelo de visão): apaga as cenas antigas do
    # vídeo, em todos os idiomas, antes do primeiro frame. Sem isso sobrariam
    # cenas de segundos que o novo intervalo não regrava. Só no início: um retry
    # com checkpoint não apaga o que já foi refeito.
    if job["options"].get("replace_scenes") and last_done_sec < 0:
        escaped = source_video.replace("\\", "\\\\").replace('"', '\\"')
        index_documents(vis_index, f'video_path = "{escaped}"', op="delete_filter", job_id=job["id"])

    # Lote pendente: o checkpoint só avança depois que o lote foi gravado com
    # sucesso, então um retry refaz no máximo SCENES_FLUSH_EVERY frames.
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
    print(f"\n🎬 Executando job #{job_id} — {job['video_name']} (prioridade {job['priority']})", flush=True)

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
            print(f"   ▶ Etapa: {step['label']} ({stype})", flush=True)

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
                except Exception as exc:      # uma conversão com erro não impede as outras nem a indexação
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
            print(f"⚠️  Job #{job_id}: {len(failures)} conversão(ões) falharam; o resto foi concluído.", flush=True)
            return
        finalize_job(job_id, "completed")
        print(f"✅ Job #{job_id} concluído!", flush=True)
    except JobInterrupted as intr:
        finalize_job(job_id, intr.reason)
        print(f"⏸️  Job #{job_id} interrompido ({intr.reason}) com checkpoint salvo.", flush=True)
    except Exception as exc:
        print(f"❌ Erro no job #{job_id}: {exc}", flush=True)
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
    generated = {f["path"] for f in list_video_files()}      # conversões não são vídeos novos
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
    """Monta o MP4 do projeto com o que foi aprovado (não usa o serviço de imagem)."""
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
    print(f"🎬 Vídeo {img['id']} montado em {time.monotonic() - started:.0f}s", flush=True)


def _assemble_audiobook(img: dict, started: float) -> None:
    """Narra os capítulos no serviço tts e grava o M4B ou MP3."""
    spec = json.loads(img["prompt"])
    ref = get_create_image(spec["cover"]) if spec["cover"] else None
    cover = imagegen.folder(ref["item_id"]) / ref["file"] if ref and ref["file"] else None
    name = f"{img['id']}.{spec['format']}"
    video.audiobook(spec, imagegen.folder(img["item_id"]) / name, cover)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"🎧 Audiolivro {img['id']} em {time.monotonic() - started:.0f}s", flush=True)


def _cut_archive_clip(img: dict, started: float) -> None:
    """Trecho de um vídeo do acervo pedido na área Criar (sem GPU)."""
    source = get_video_by_id(img["source_video_id"]) if img["source_video_id"] else None
    src = source and next((p for p in (source.get("raw_path"), source.get("play_path")) if p and os.path.isfile(p)), None)
    if not src:
        raise video.VideoError("source_missing")
    name = f"{img['id']}.mp4"
    video.cut_clip(src, img["source_start"], img["source_end"], imagegen.folder(img["item_id"]) / name)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"✂️  Trecho {img['id']} do acervo em {time.monotonic() - started:.0f}s", flush=True)


def _upscale_image(img: dict, started: float) -> None:
    """Ampliação de uma imagem do projeto. Lanczos sai daqui; os modelos rodam no serviço `upscaler`,
    que só enxerga VIDEOS_PATH/.edits."""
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
        imagegen.free_memory()          # a placa fica livre para o modelo de ampliação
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
            video.convert_image(str(big), out, size)     # tamanho exato, qualquer que seja a escala do modelo
        finally:
            shutil.rmtree(work, ignore_errors=True)
    finish_create_image(img["id"], file=name, seconds=round(time.monotonic() - started, 1))
    print(f"🔍 Imagem {img['id']} ampliada ({img['engine']}) em {time.monotonic() - started:.0f}s", flush=True)


def run_next_image() -> bool:
    """Gera a próxima imagem da aba Criar. Divide o laço com os vídeos: um trabalho de GPU por vez."""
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
        imagegen.unload_ollama()        # o tradutor sai da VRAM antes de o modelo de imagem entrar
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
        print(f"🖼️  Imagem {img['id']} ({img['engine']}) em {time.monotonic() - started:.0f}s", flush=True)
    except Exception as e:          # uma imagem com erro nunca derruba o worker
        finish_create_image(img["id"], error=str(e) or e.__class__.__name__)
        print(f"⚠️  Imagem {img['id']} falhou: {e}", flush=True)
    return True


def _tech_loop() -> None:
    """Ficha técnica em paralelo aos jobs: não usa GPU e não espera uma transcrição terminar."""
    while True:
        try:
            derived.sync(VIDEOS_PATH)        # áudios extraídos antes de existirem como itens
            tech.scan()
            webcopy.sweep()                  # MPEG-2, H.265 etc. ganham um MP4 que o navegador abre
        except Exception as e:
            print(f"⚠️ Ficha técnica: {e}", flush=True)
        time.sleep(TECH_SCAN_SECONDS)


def _quality_loop() -> None:
    """Loudness e forma de onda, um arquivo por vez, sem atrapalhar a fila: usa só CPU."""
    while True:
        try:
            audio_quality.scan()
        except Exception as e:
            print(f"⚠️ Qualidade do áudio: {e}", flush=True)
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
        print(f"🔄 {recovered} job(s) recuperado(s) após reinício/queda de energia.", flush=True)

    if args.scan_once:
        added = enqueue_existing_videos()
        print(f"📂 Scan inicial: {added} vídeo(s) enfileirado(s).", flush=True)

    requeue_running_images()
    images_loaded = False

    print(f"🚀 Worker '{worker_id}' pronto e aguardando jobs na fila...", flush=True)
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

        # imagens primeiro: são curtas e há alguém olhando a tela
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
                print("🏁 Fila vazia (--scan-once concluído).", flush=True)
                break
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
