# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Quem fala: separa a fala por pessoa (diarização) e guarda os nomes dados a cada uma.

Roda no worker, só na CPU, com sherpa-onnx (Apache 2.0). Modelos baixados no primeiro uso, ambos de uso
comercial: segmentação pyannote 3.0 (MIT) e voz CAM++ da 3D-Speaker (Apache 2.0). Não reconhece ninguém
pelo nome: diz que o trecho é da "Pessoa 1", e quem dá o nome é a pessoa usuária."""

from __future__ import annotations

import json
import os
import shutil
import tarfile
import tempfile
import urllib.request
import wave
from pathlib import Path

from shared.db import get_db, utc_now

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEGMENTATION = f"{RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
EMBEDDING = f"{RELEASES}/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
MAX_SECONDS = 3 * 3600
MAX_SPEAKERS = 20
MAX_NAME = 60


def models_dir() -> Path:
    return Path(os.environ.get("SPEAKER_MODELS_PATH", "/data/models/speakers"))


def _fetch(url: str, dest: Path) -> None:
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(url, timeout=120) as r:
            shutil.copyfileobj(r, out)
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)


def ensure_models() -> tuple[str, str]:
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    segmentation, embedding = folder / "segmentation.onnx", folder / "embedding.onnx"
    if not embedding.exists():
        _fetch(EMBEDDING, embedding)
    if not segmentation.exists():
        archive = folder / "segmentation.tar.bz2"
        _fetch(SEGMENTATION, archive)
        with tarfile.open(archive) as tar:          # só o arquivo do modelo, com o nome que escolhemos
            member = next(m for m in tar.getmembers() if m.isfile() and m.name.endswith("/model.onnx"))
            with tar.extractfile(member) as src, open(segmentation.with_suffix(".part"), "wb") as out:
                shutil.copyfileobj(src, out)
        os.replace(segmentation.with_suffix(".part"), segmentation)
        archive.unlink()
    return str(segmentation), str(embedding)


def diarize(wav: str, count: int = 0, progress=None) -> list[dict]:
    """`wav` mono 16 kHz PCM 16 bits. `count` = quantas pessoas, ou 0 para estimar."""
    import numpy as np
    import sherpa_onnx

    segmentation, embedding = ensure_models()
    threads = min(4, os.cpu_count() or 1)
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=segmentation),
            num_threads=threads),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=embedding, num_threads=threads),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=count or -1, threshold=0.7),
        min_duration_on=0.3, min_duration_off=0.5)
    if not config.validate():
        raise RuntimeError("modelos de voz inválidos")
    engine = sherpa_onnx.OfflineSpeakerDiarization(config)
    with wave.open(wav, "rb") as f:
        audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768

    def step(done: int, total: int) -> int:
        if progress and total:
            progress(done / total)
        return 0

    result = engine.process(audio, callback=step).sort_by_start_time()
    return relabel([{"start": round(r.start, 2), "end": round(r.end, 2), "speaker": r.speaker} for r in result])


def relabel(turns: list[dict]) -> list[dict]:
    """Numera as pessoas pela ordem em que começam a falar: 1, 2, 3…"""
    order: dict = {}
    return [{**t, "speaker": order.setdefault(t["speaker"], len(order) + 1)} for t in turns]


def save(video_id: int, turns: list[dict], db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:                          # rodar de novo renumera: os nomes antigos não valem mais
        conn.execute("INSERT OR REPLACE INTO speakers (video_id, turns_json, names_json, created_at) "
                     "VALUES (?, ?, '{}', ?)", (video_id, json.dumps(turns), utc_now()))
    finally:
        conn.close()


def _row(video_id: int, db_path):
    conn = get_db(db_path)
    try:
        return conn.execute("SELECT * FROM speakers WHERE video_id = ?", (video_id,)).fetchone()
    finally:
        conn.close()


def get(video_id: int, db_path: str | None = None) -> dict:
    row = _row(video_id, db_path)
    conn = get_db(db_path)
    try:
        job = conn.execute(
            "SELECT j.id, j.status, j.progress_pct, j.error_message FROM jobs j WHERE j.video_id = ? AND EXISTS "
            "(SELECT 1 FROM job_steps s WHERE s.job_id = j.id AND s.step_type = 'speakers') "
            "ORDER BY j.id DESC LIMIT 1", (video_id,)).fetchone()
    finally:
        conn.close()
    turns = json.loads(row["turns_json"]) if row else []
    names = json.loads(row["names_json"]) if row else {}
    seconds: dict[int, float] = {}
    for t in turns:
        seconds[t["speaker"]] = seconds.get(t["speaker"], 0) + t["end"] - t["start"]
    return {"status": "ok" if row else "none", "turns": turns,
            "speakers": [{"id": n, "name": names.get(str(n), ""), "seconds": round(seconds[n], 1)} for n in sorted(seconds)],
            "job": dict(job) if job else None}


def rename(video_id: int, names, db_path: str | None = None) -> bool:
    if not isinstance(names, dict) or len(names) > MAX_SPEAKERS * 5:
        raise ValueError("names")
    clean = {str(int(k)): str(v).strip()[:MAX_NAME] for k, v in names.items() if str(v or "").strip()}
    conn = get_db(db_path)
    try:
        return conn.execute("UPDATE speakers SET names_json = ? WHERE video_id = ?",
                            (json.dumps(clean, ensure_ascii=False), video_id)).rowcount > 0
    finally:
        conn.close()
