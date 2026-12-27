# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Quem fala: separa a fala por pessoa (diarização) e guarda os nomes dados a cada uma.

Roda no worker, só na CPU, com sherpa-onnx (Apache 2.0) e o modelo de voz CAM++ da 3D-Speaker (Apache 2.0),
baixado no primeiro uso. Cada linha da transcrição vira uma "impressão de voz" e as parecidas são agrupadas
(uma linha com duas pessoas fica com uma só). Não reconhece ninguém pelo nome: diz que o trecho é da
"Pessoa 1", e quem dá o nome é a pessoa usuária."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import urllib.request
import wave
from pathlib import Path

from shared.db import get_db, utc_now

EMBEDDING = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
             "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx")
MAX_SECONDS = 3 * 3600
MAX_SPEAKERS = 20
MAX_NAME = 60
SAME_VOICE = 0.62          # semelhança média (cosseno) a partir da qual dois grupos são a mesma pessoa
SOLID_LINE = 1.5           # linhas mais curtas não formam pessoa: vão para a voz mais parecida
MIN_LINE = 0.4
MIN_SHARE = 0.05           # voz com menos que isso da fala é resto: junta-se à principal mais parecida
MAX_CLUSTERED = 3000


def models_dir() -> Path:
    return Path(os.environ.get("SPEAKER_MODELS_PATH", "/data/models/speakers"))


def ensure_model() -> str:
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "embedding.onnx"
    if not model.exists():
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out, urllib.request.urlopen(EMBEDDING, timeout=120) as r:
                shutil.copyfileobj(r, out)
            os.replace(tmp, model)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return str(model)


def cluster(vectors, count: int = 0, threshold: float = SAME_VOICE) -> list[int]:
    """Agrupamento aglomerativo por semelhança média. `count` força a quantidade de pessoas."""
    import numpy as np

    n = len(vectors)
    sims = np.array(vectors @ vectors.T, dtype=np.float64)
    np.fill_diagonal(sims, -np.inf)
    size = np.ones(n)
    labels = list(range(n))
    groups = n
    while groups > max(1, count):
        a, b = divmod(int(np.argmax(sims)), n)
        if not count and sims[a, b] < threshold:
            break
        merged = (size[a] * sims[a] + size[b] * sims[b]) / (size[a] + size[b])
        sims[a], sims[:, a] = merged, merged
        sims[a, a] = -np.inf
        sims[b], sims[:, b] = -np.inf, -np.inf
        size[a] += size[b]
        labels = [a if x == b else x for x in labels]
        groups -= 1
    return labels


def assign(vectors, durations: list[float], count: int = 0) -> list[int]:
    """Uma pessoa por linha: agrupa as linhas longas e encaixa as curtas no grupo mais parecido."""
    import numpy as np

    solid = [i for i, d in enumerate(durations) if d >= SOLID_LINE] or list(range(len(durations)))
    if len(solid) > MAX_CLUSTERED:
        solid = solid[:: len(solid) // MAX_CLUSTERED + 1]
    found = cluster(vectors[solid])
    total = {k: sum(durations[i] for i, g in zip(solid, found) if g == k) for k in set(found)}
    ranked = sorted(total, key=total.get, reverse=True)
    if count and len(ranked) < count:          # pediram mais pessoas do que o limiar achou: divide até chegar
        found = cluster(vectors[solid], count)
        ranked = sorted(set(found))
    elif count:
        ranked = ranked[:count]
    else:
        ranked = [k for k in ranked if total[k] >= MIN_SHARE * sum(total.values())] or ranked[:1]
    centers = np.stack([vectors[[i for i, g in zip(solid, found) if g == k]].mean(axis=0) for k in ranked])
    labels = [int(x) for x in np.argmax(vectors @ centers.T, axis=1)]
    for i, group in zip(solid, found):
        if group in ranked:
            labels[i] = ranked.index(group)
    return labels


def diarize(wav: str, lines: list[tuple[float, float]], count: int = 0, progress=None) -> list[dict]:
    """`wav` mono 16 kHz PCM 16 bits; `lines` = (início, fim) de cada linha da transcrição."""
    import numpy as np
    import sherpa_onnx

    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=ensure_model(), num_threads=min(4, os.cpu_count() or 1)))
    with wave.open(wav, "rb") as f:
        audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    kept, vectors = [], []
    for n, (start, end) in enumerate(lines):
        piece = audio[int(start * 16000): int(min(end, start + 30) * 16000)]
        if len(piece) >= MIN_LINE * 16000:
            stream = extractor.create_stream()
            stream.accept_waveform(16000, piece)
            stream.input_finished()
            if extractor.is_ready(stream):
                v = np.array(extractor.compute(stream), dtype=np.float32)
                vectors.append(v / (np.linalg.norm(v) or 1.0))
                kept.append((start, end))
        if progress:
            progress((n + 1) / len(lines))
    if not kept:
        return []
    labels = assign(np.stack(vectors), [e - s for s, e in kept], count)
    return relabel([{"start": round(s, 2), "end": round(e, 2), "speaker": g} for (s, e), g in zip(kept, labels)])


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
