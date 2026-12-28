# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""
SQLite (WAL) persistence layer shared between `web` and `indexer`.
Manages users, API keys, global settings, chunked uploads,
the video catalog and the job/step queue with checkpoints and post-crash recovery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from shared import conversion
from shared.messages import message

DB_PATH_DEFAULT = "/data/vidfind.db"

SUPPORTED_LANGUAGES = ("pt-BR", "en", "es")
WHISPER_LANG_MAP = {
    "pt-BR": "pt",
    "pt": "pt",
    "en": "en",
    "es": "es",
}
LANG_LABELS = {
    "pt-BR": "Português (Brasil)",
    "en": "English",
    "es": "Español",
}

DEFAULT_SETTINGS = {
    "default_timebox_interval": "10",
    "default_language": "en",          # new installations; existing ones keep the stored value
    "max_concurrent_jobs": "1",
    "inbox_subdir": "_inbox",
    "default_proxy_resolution": "720p",
    "queue_editors": "1",          # editors see the whole queue (0 = only their own uploads)
    "conversion_device": "auto",
    "conversion_force_cpu": "0",
    "conversion_gpu": "",          # JSON of the test run by the worker on startup
    "upscale_default": "auto",     # default upscaling engine (shared/upscaling.py)
    "upscale_disabled": "[]",      # engines turned off by the admin
    "upscale_hardware": "",        # JSON of the card seen by the worker on startup
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_db_path(db_path: str | None = None) -> str:
    return db_path or os.environ.get("DB_PATH", DB_PATH_DEFAULT)


def get_db(db_path: str | None = None) -> sqlite3.Connection:
    path = get_db_path(db_path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn


# ── Password & API Key hashing (stdlib only) ──────────────────────────────────

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iterations = 260000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2:sha256:{iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        meta, salt_hex, hash_hex = stored_hash.split("$")
        _, algo, iter_s = meta.split(":")
        dk = hashlib.pbkdf2_hmac(
            algo,
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iter_s),
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def generate_api_key() -> tuple[str, str, str]:
    """Return (raw_key, key_prefix, key_hash)."""
    raw = "vf_" + secrets.token_urlsafe(32)
    prefix = raw[:10]
    key_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, prefix, key_hash


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


# ── Schema initialization ─────────────────────────────────────────────────────

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'editor')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    scopes TEXT NOT NULL DEFAULT 'read',
    last_used_at TEXT,
    expires_at TEXT,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    filename TEXT NOT NULL,
    target_folder TEXT NOT NULL DEFAULT '',
    total_size INTEGER NOT NULL,
    chunk_size INTEGER NOT NULL,
    total_chunks INTEGER NOT NULL,
    received_chunks_json TEXT NOT NULL DEFAULT '[]',
    temp_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploading',
    raw_path TEXT,
    probe_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_path TEXT NOT NULL UNIQUE,
    play_path TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    duration REAL,
    width INTEGER,
    height INTEGER,
    fps REAL,
    size_bytes INTEGER,
    primary_lang TEXT NOT NULL DEFAULT 'pt-BR',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL     -- de qual vídeo este nasceu
);

-- ficha técnica (shared/tech.py): campos de filtro em colunas, o resto no JSON do ffprobe
CREATE TABLE IF NOT EXISTS video_tech (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    file_size INTEGER,
    file_mtime REAL,
    probed_at TEXT NOT NULL,
    error TEXT,
    container TEXT,
    duration REAL,
    bit_rate INTEGER,
    video_codec TEXT,
    width INTEGER,                 -- já com a rotação aplicada
    height INTEGER,
    fps REAL,
    video_bit_rate INTEGER,
    pix_fmt TEXT,
    resolution TEXT,               -- 4k | fhd | hd | sd
    orientation TEXT,              -- horizontal | vertical | square
    audio_tracks INTEGER,
    subtitle_tracks INTEGER,
    probe_json TEXT,
    fps_mode TEXT,                 -- cfr | vfr | '' (não se aplica) | NULL (falta medir)
    fps_min REAL,
    fps_max REAL,
    fps_irregular INTEGER
);

CREATE TABLE IF NOT EXISTS video_audio_tracks (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,     -- 1 = primeira faixa de áudio
    codec TEXT,
    channels INTEGER,
    channel_layout TEXT,
    sample_rate INTEGER,
    bit_rate INTEGER,
    language TEXT,
    title TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (video_id, position)
);

-- qualidade de cada faixa de áudio (shared/audio_quality.py)
CREATE TABLE IF NOT EXISTS audio_quality (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    path TEXT NOT NULL,
    file_size INTEGER,
    file_mtime REAL,
    analyzed_at TEXT NOT NULL,
    error TEXT,
    lufs REAL,
    data_json TEXT NOT NULL DEFAULT '{}',
    issues_json TEXT NOT NULL DEFAULT '[]',
    peaks_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (video_id, position)
);

-- metadados preenchidos por pessoas (shared/audio_meta.py): função das faixas, direitos e onde o áudio foi usado
CREATE TABLE IF NOT EXISTS audio_track_info (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (video_id, position)
);

CREATE TABLE IF NOT EXISTS media_rights (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    author TEXT NOT NULL DEFAULT '',
    holder TEXT NOT NULL DEFAULT '',
    isrc TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL DEFAULT '',
    valid_until TEXT NOT NULL DEFAULT '',
    usage_notes TEXT NOT NULL DEFAULT '',
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audio_uses (
    audio_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    PRIMARY KEY (audio_id, video_id)
);

-- quem fala em cada trecho (shared/speakers.py)
CREATE TABLE IF NOT EXISTS speakers (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    turns_json TEXT NOT NULL,
    names_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','paused','canceling','canceled','completed','failed')),
    priority INTEGER NOT NULL DEFAULT 5,
    options_json TEXT NOT NULL DEFAULT '{}',
    worker_id TEXT,
    heartbeat_at TEXT,
    progress_pct REAL NOT NULL DEFAULT 0.0,
    current_step TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    step_order INTEGER NOT NULL,
    step_type TEXT NOT NULL,
    label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','running','paused','completed','failed','skipped','canceled')),
    progress_pct REAL NOT NULL DEFAULT 0.0,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    error_message TEXT,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_prio ON jobs(status, priority DESC, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_jobs_video_id ON jobs(video_id);
CREATE INDEX IF NOT EXISTS idx_job_steps_job_id ON job_steps(job_id, step_order ASC);
CREATE INDEX IF NOT EXISTS idx_videos_play_path ON videos(play_path);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash);

CREATE TABLE IF NOT EXISTS ai_providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind TEXT NOT NULL DEFAULT 'local' CHECK(kind IN ('local', 'remote')),
    api_type TEXT NOT NULL CHECK(api_type IN ('ollama', 'openai_compat')),
    base_url TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER NOT NULL REFERENCES ai_providers(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    label TEXT NOT NULL,
    roles TEXT NOT NULL DEFAULT 'admin,editor',
    is_default INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE(provider_id, model)
);

CREATE TABLE IF NOT EXISTS ai_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_conv_user ON ai_conversations(user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
    content TEXT NOT NULL,
    model_id INTEGER,
    sources TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_msg_conv ON ai_messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS user_prefs (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS ai_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    user_id INTEGER,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    model_id INTEGER,
    model TEXT,
    conversation_id INTEGER,
    total_ms INTEGER,
    ttft_ms INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    tokens_per_sec REAL,
    estimated INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 0,
    queue_busy INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ai_metrics_created ON ai_metrics(created_at DESC);

CREATE TABLE IF NOT EXISTS ai_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'paste',
    source_url TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    original_body TEXT NOT NULL,
    has_scripts INTEGER NOT NULL DEFAULT 0,
    files TEXT NOT NULL DEFAULT '[]',
    script_files TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','active','disabled')),
    roles TEXT NOT NULL DEFAULT 'admin,editor',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_recipes_owner ON ai_recipes(owner_id);

CREATE TABLE IF NOT EXISTS ai_recipe_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES ai_recipes(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE(recipe_id, version)
);

CREATE TABLE IF NOT EXISTS ai_recipe_shares (
    recipe_id INTEGER NOT NULL REFERENCES ai_recipes(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    access TEXT NOT NULL DEFAULT 'use' CHECK(access IN ('use','edit')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (recipe_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_ai_recipe_shares_user ON ai_recipe_shares(user_id);
CREATE TABLE IF NOT EXISTS create_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK(type IN ('element','project')),
    kind TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_create_items_owner ON create_items(owner_id, type);

CREATE TABLE IF NOT EXISTS create_versions (
    item_id INTEGER NOT NULL REFERENCES create_items(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    data TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, version)
);

CREATE TABLE IF NOT EXISTS create_shares (
    item_id INTEGER NOT NULL REFERENCES create_items(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    access TEXT NOT NULL DEFAULT 'use' CHECK(access IN ('use','edit')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_create_shares_user ON create_shares(user_id);

CREATE TABLE IF NOT EXISTS create_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES create_items(id) ON DELETE CASCADE,
    user_id INTEGER,
    target TEXT NOT NULL CHECK(target IN ('candidate','sheet','scene','clip','video','audiobook','image')),
    scene_id TEXT NOT NULL DEFAULT '',
    view TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    instruction TEXT NOT NULL DEFAULT '',
    refs TEXT NOT NULL DEFAULT '[]',
    width INTEGER NOT NULL DEFAULT 1024,
    height INTEGER NOT NULL DEFAULT 1024,
    seed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','done','failed')),
    error TEXT NOT NULL DEFAULT '',
    file TEXT NOT NULL DEFAULT '',
    approved INTEGER NOT NULL DEFAULT 0,
    seconds REAL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_create_images_item ON create_images(item_id);
CREATE INDEX IF NOT EXISTS idx_create_images_status ON create_images(status);

CREATE TABLE IF NOT EXISTS ai_edit_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    recipe_id INTEGER REFERENCES ai_recipes(id) ON DELETE SET NULL,
    recipe_version INTEGER,
    recipe_name TEXT NOT NULL DEFAULT '',
    instruction TEXT NOT NULL DEFAULT '',
    model_id INTEGER,
    plan_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK(status IN ('proposed','approved','discarded')),
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    output_path TEXT,
    created_at TEXT NOT NULL,
    approved_at TEXT,
    origin TEXT NOT NULL DEFAULT 'ai',          -- manual | ai
    title TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',        -- sobrevive à remoção do modelo
    prompt_json TEXT NOT NULL DEFAULT '',       -- mensagens enviadas e resposta do modelo, como foram
    proposal_json TEXT NOT NULL DEFAULT '',     -- reservado: proposta da IA antes dos ajustes
    batch_id TEXT NOT NULL DEFAULT '',          -- reservado: cortes de um mesmo pedido
    promoted_video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL   -- corte salvo como vídeo original
);
CREATE INDEX IF NOT EXISTS idx_ai_edit_plans_user ON ai_edit_plans(user_id, id);

CREATE TABLE IF NOT EXISTS downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','completed','failed','canceled')),
    title TEXT NOT NULL DEFAULT '',
    site TEXT NOT NULL DEFAULT '',
    progress_pct REAL NOT NULL DEFAULT 0.0,
    speed_bps REAL,
    video_ids TEXT NOT NULL DEFAULT '[]',
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status, id);
CREATE INDEX IF NOT EXISTS idx_downloads_user ON downloads(user_id, id);

CREATE TABLE IF NOT EXISTS conversion_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE,   -- NULL = perfil do sistema
    slug TEXT UNIQUE,                                          -- só nos do sistema
    name TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conversion_profiles_owner ON conversion_profiles(owner_id);

CREATE TABLE IF NOT EXISTS video_files (
    path TEXT PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    codec TEXT NOT NULL,
    height INTEGER,
    size_bytes INTEGER,
    device TEXT,                                               -- cpu | nvidia
    seconds REAL,                                              -- tempo da conversão
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_video_files_video ON video_files(video_id);

-- conversor (shared/convert.py): perfis da pessoa e arquivos pedidos, ligados ao item original
CREATE TABLE IF NOT EXISTS convert_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    job_id INTEGER,
    name TEXT NOT NULL,                                        -- nome do perfil; vazio = predefinido ou avulso
    preset TEXT,                                               -- chave em shared/convert.py: PRESETS
    spec_json TEXT NOT NULL,
    tracks_json TEXT NOT NULL,
    playable INTEGER NOT NULL DEFAULT 0,
    estimate_bytes INTEGER,
    output_path TEXT,
    size_bytes INTEGER,
    device TEXT,
    created_at TEXT NOT NULL,
    batch TEXT NOT NULL DEFAULT ''                             -- conversões pedidas juntas, para vários arquivos
);
CREATE INDEX IF NOT EXISTS idx_conversions_video ON conversions(video_id);
CREATE INDEX IF NOT EXISTS idx_conversions_user ON conversions(user_id, id);

-- item do acervo tirado de um vídeo (o áudio de uma faixa ou um quadro); o vídeo é videos.source_video_id
CREATE TABLE IF NOT EXISTS derived_items (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                                        -- 'audio' | 'frame'
    track INTEGER,
    start_s REAL NOT NULL DEFAULT 0,                           -- áudio: início do trecho; quadro: o instante
    end_s REAL                                                 -- NULL = até o fim
);

-- cópia para web (shared/webcopy.py): conversion_id NULL = o navegador já abre o original
CREATE TABLE IF NOT EXISTS web_copies (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    conversion_id INTEGER,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_tags (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (video_id, tag_id)
);

-- comentários no instante do vídeo e status de revisão (shared/review.py)
CREATE TABLE IF NOT EXISTS video_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    parent_id INTEGER REFERENCES video_comments(id) ON DELETE CASCADE,   -- resposta (um nível só)
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    time REAL,                     -- instante em segundos; NULL = sobre o vídeo todo
    body TEXT NOT NULL,
    resolved_at TEXT,
    resolved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_video_comments_video ON video_comments(video_id);

CREATE TABLE IF NOT EXISTS video_reviews (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('review','changes','approved')),
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

--- campos personalizados definidos pelo admin e preenchidos por vídeo (shared/fields.py)
CREATE TABLE IF NOT EXISTS custom_fields (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id INTEGER REFERENCES collections(id) ON DELETE CASCADE,   -- NULL = todas as coleções
    name TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('text','number','date','choice','boolean')),
    options_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_field_values (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    field_id INTEGER NOT NULL REFERENCES custom_fields(id) ON DELETE CASCADE,
    value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user','ai')),   -- 'ai' = sugestão aceita por uma pessoa
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (video_id, field_id)
);
"""


def _ensure_collection(conn, folder: str, created_by: int | None) -> None:
    from shared.collections_registry import key_of
    key = key_of(folder)
    if not key or key.startswith((".", "_")):
        return
    now = utc_now()
    conn.execute(
        "INSERT OR IGNORE INTO collections (folder, name, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (key, key, created_by, now, now),
    )


def _allow_video_targets(conn) -> None:
    """Old databases refuse the new targets (video, audiobook, image): recreates `create_images` keeping the rows."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'create_images'").fetchone()
    if not row or all(f"'{t}'" in row["sql"] for t in ("video", "audiobook", "image")):
        return
    new = re.sub(r"target IN \([^)]*\)", "target IN ('candidate','sheet','scene','clip','video','audiobook','image')", row["sql"])
    new = new.replace("create_images", "create_images_new", 1)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(new)
        conn.execute("INSERT INTO create_images_new SELECT * FROM create_images")
        conn.execute("DROP TABLE create_images")
        conn.execute("ALTER TABLE create_images_new RENAME TO create_images")
        conn.execute("CREATE INDEX idx_create_images_item ON create_images(item_id)")
        conn.execute("CREATE INDEX idx_create_images_status ON create_images(status)")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def init_db(db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _allow_video_targets(conn)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_skills)").fetchall()}
        if "script_files" not in cols:        # databases created before step 8
            conn.execute("ALTER TABLE ai_skills ADD COLUMN script_files TEXT NOT NULL DEFAULT '{}'")
        if "batch" not in {r["name"] for r in conn.execute("PRAGMA table_info(conversions)").fetchall()}:
            conn.execute("ALTER TABLE conversions ADD COLUMN batch TEXT NOT NULL DEFAULT ''")
        if "info_json" not in {r["name"] for r in conn.execute("PRAGMA table_info(conversions)").fetchall()}:
            conn.execute("ALTER TABLE conversions ADD COLUMN info_json TEXT")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(video_tech)").fetchall()}
        for name, kind in (("fps_mode", "TEXT"), ("fps_min", "REAL"), ("fps_max", "REAL"), ("fps_irregular", "INTEGER")):
            if name not in cols:
                conn.execute(f"ALTER TABLE video_tech ADD COLUMN {name} {kind}")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(video_files)").fetchall()}
        for name, kind in (("device", "TEXT"), ("seconds", "REAL")):
            if name not in cols:
                conn.execute(f"ALTER TABLE video_files ADD COLUMN {name} {kind}")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_edit_plans)").fetchall()}
        for name, default in (("origin", "ai"), ("title", ""), ("model_name", ""), ("prompt_json", ""),
                              ("proposal_json", ""), ("batch_id", "")):
            if name not in cols:
                conn.execute(f"ALTER TABLE ai_edit_plans ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
        for table, name in (("ai_edit_plans", "promoted_video_id"), ("videos", "source_video_id")):
            if name not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} INTEGER REFERENCES videos(id) ON DELETE SET NULL")
        # times and tokens of every process; archive source of what the Create area takes from a video
        for table, columns in (
            ("job_steps", ("prompt_tokens INTEGER", "completion_tokens INTEGER")),
            ("downloads", ("started_at TEXT", "finished_at TEXT")),
            ("create_images", ("started_at TEXT", "finished_at TEXT", "prompt_tokens INTEGER",
                               "completion_tokens INTEGER",
                               "source_video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL",
                               "source_name TEXT NOT NULL DEFAULT ''", "source_start REAL", "source_end REAL")),
        ):
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column in columns:
                if column.split()[0] not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        # Creative area per person: NULL follows the default (setting `create_editors`)
        if "create_access" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}:
            conn.execute("ALTER TABLE users ADD COLUMN create_access INTEGER")
        now = utc_now()
        for key, val in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, val, now),
            )
        for slug, (name, spec) in conversion.SYSTEM_PROFILES.items():
            conn.execute(
                "INSERT INTO conversion_profiles (slug, name, spec_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(slug) DO UPDATE SET name = excluded.name, spec_json = excluded.spec_json",
                (slug, name, json.dumps(spec), now, now),
            )
        # default collection (videos directly in RAW/): folder '', name the admin can change
        conn.execute("INSERT OR IGNORE INTO collections (folder, name, created_at, updated_at) VALUES ('', 'RAW', ?, ?)",
                     (now, now))
        # folders that already existed in the archive become collections
        for row in conn.execute("SELECT DISTINCT folder FROM videos").fetchall():
            _ensure_collection(conn, row["folder"], None)
    finally:
        conn.close()


# ── Users & API Keys ──────────────────────────────────────────────────────────

def ensure_default_admin(
    email: str | None = None,
    password: str | None = None,
    name: str = "Administrador",
    db_path: str | None = None,
) -> dict | None:
    """Create initial admin account if no users exist yet."""
    email = (email or os.environ.get("ADMIN_EMAIL", "")).strip()
    password = password or os.environ.get("ADMIN_PASSWORD", "")
    if not email or not password:
        return None
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
        if row["cnt"] > 0:
            return None
        now = utc_now()
        cur = conn.execute(
            """
            INSERT INTO users (email, name, password_hash, role, active, created_at)
            VALUES (?, ?, ?, 'admin', 1, ?)
            """,
            (email.lower(), name, hash_password(password), now),
        )
        return {
            "id": cur.lastrowid,
            "email": email.lower(),
            "name": name,
            "role": "admin",
        }
    finally:
        conn.close()


def has_any_user(db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
        return row["cnt"] > 0
    finally:
        conn.close()


def create_user(
    email: str,
    name: str,
    password: str,
    role: str = "editor",
    db_path: str | None = None,
) -> dict:
    if role not in ("admin", "editor"):
        raise ValueError("role must be 'admin' or 'editor'")
    conn = get_db(db_path)
    try:
        now = utc_now()
        cur = conn.execute(
            """
            INSERT INTO users (email, name, password_hash, role, active, created_at)
            VALUES (?, ?, ?, ?, 1, ?)
            """,
            (email.strip().lower(), name.strip(), hash_password(password), role, now),
        )
        return get_user_by_id(cur.lastrowid, db_path=db_path)
    finally:
        conn.close()


def authenticate_user(email: str, password: str, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ? AND active = 1",
            (email.strip().lower(),),
        ).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            return None
        return _user_dict(row)
    finally:
        conn.close()


def get_user_by_id(user_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _user_dict(row) if row else None
    finally:
        conn.close()


def list_users(db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
        return [_user_dict(r) for r in rows]
    finally:
        conn.close()


def update_user(
    user_id: int,
    *,
    name: str | None = None,
    role: str | None = None,
    active: bool | None = None,
    password: str | None = None,
    create_access: bool | str | None = "keep",     # True/False allows or blocks, None goes back to the default
    db_path: str | None = None,
) -> dict | None:
    fields, params = [], []
    if name is not None:
        fields.append("name = ?")
        params.append(name.strip())
    if role is not None:
        if role not in ("admin", "editor"):
            raise ValueError("invalid role")
        fields.append("role = ?")
        params.append(role)
    if active is not None:
        fields.append("active = ?")
        params.append(1 if active else 0)
    if create_access != "keep":
        fields.append("create_access = ?")
        params.append(None if create_access is None else int(bool(create_access)))
    if password:
        fields.append("password_hash = ?")
        params.append(hash_password(password))
    if not fields:
        return get_user_by_id(user_id, db_path=db_path)
    params.append(user_id)
    conn = get_db(db_path)
    try:
        conn.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", params)
        return get_user_by_id(user_id, db_path=db_path)
    finally:
        conn.close()


def _user_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "create_access": None if row["create_access"] is None else bool(row["create_access"]),
    }


def create_api_key(
    user_id: int,
    name: str,
    scopes: str = "read",
    expires_days: int | None = None,
    db_path: str | None = None,
) -> dict:
    raw, prefix, key_hash = generate_api_key()
    now = utc_now()
    expires_at = None
    if expires_days and int(expires_days) > 0:
        expires_at = (
            datetime.now(timezone.utc) + timedelta(days=int(expires_days))
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO api_keys (user_id, name, key_prefix, key_hash, scopes, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, name.strip(), prefix, key_hash, scopes, expires_at, now),
        )
        return {
            "id": cur.lastrowid,
            "name": name.strip(),
            "key": raw,
            "key_prefix": prefix,
            "scopes": scopes,
            "expires_at": expires_at,
            "created_at": now,
        }
    finally:
        conn.close()


def authenticate_api_key(raw_key: str, db_path: str | None = None) -> dict | None:
    if not raw_key:
        return None
    key_hash = hash_api_key(raw_key.strip())
    conn = get_db(db_path)
    try:
        row = conn.execute(
            """
            SELECT k.id AS key_id, k.scopes, k.expires_at, k.revoked_at,
                   u.id, u.email, u.name, u.role, u.active, u.created_at, u.create_access
            FROM api_keys k
            JOIN users u ON u.id = k.user_id
            WHERE k.key_hash = ?
            """,
            (key_hash,),
        ).fetchone()
        if not row or row["revoked_at"] or not row["active"]:
            return None
        if row["expires_at"] and row["expires_at"] < utc_now():
            return None
        conn.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
            (utc_now(), row["key_id"]),
        )
        user = _user_dict(row)
        user["auth_type"] = "api_key"
        user["api_key_id"] = row["key_id"]
        user["scopes"] = [s.strip() for s in row["scopes"].split(",") if s.strip()]
        return user
    finally:
        conn.close()


def list_api_keys(user_id: int | None = None, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        if user_id is not None:
            rows = conn.execute(
                """
                SELECT k.*, u.email AS user_email, u.name AS user_name
                FROM api_keys k JOIN users u ON u.id = k.user_id
                WHERE k.user_id = ?
                ORDER BY k.created_at DESC
                """,
                (user_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT k.*, u.email AS user_email, u.name AS user_name
                FROM api_keys k JOIN users u ON u.id = k.user_id
                ORDER BY k.created_at DESC
                """
            ).fetchall()
        return [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "user_email": r["user_email"],
                "user_name": r["user_name"],
                "name": r["name"],
                "key_prefix": r["key_prefix"],
                "scopes": r["scopes"],
                "last_used_at": r["last_used_at"],
                "expires_at": r["expires_at"],
                "revoked_at": r["revoked_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def revoke_api_key(key_id: int, user_id: int | None = None, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        now = utc_now()
        if user_id is not None:
            cur = conn.execute(
                "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (now, key_id, user_id),
            )
        else:
            cur = conn.execute(
                "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (now, key_id),
            )
        return cur.rowcount > 0
    finally:
        conn.close()


# ── Settings ──────────────────────────────────────────────────────────────────

def get_all_settings(db_path: str | None = None) -> dict[str, str]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        out = dict(DEFAULT_SETTINGS)
        for r in rows:
            out[r["key"]] = r["value"]
        return out
    finally:
        conn.close()


def get_setting(key: str, default: str = "", db_path: str | None = None) -> str:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row:
            return row["value"]
        return DEFAULT_SETTINGS.get(key, default)
    finally:
        conn.close()


def set_setting(key: str, value: str, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, str(value), utc_now()),
        )
    finally:
        conn.close()


# ── AI providers & models ─────────────────────────────────────────────────────

AI_API_TYPES = ("ollama", "openai_compat")   # remote ones (Claude/OpenAI/Gemini) come later
AI_ROLES = ("admin", "editor")


def _provider_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    return d


def _model_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    d["is_default"] = bool(d["is_default"])
    d["roles"] = [r for r in (d.get("roles") or "").split(",") if r]
    return d


def _clean_roles(roles) -> str:
    if isinstance(roles, str):
        roles = roles.split(",")
    clean = [r.strip() for r in (roles or []) if r.strip() in AI_ROLES]
    return ",".join(dict.fromkeys(clean))


def create_ai_provider(name: str, api_type: str, base_url: str, kind: str = "local",
                       db_path: str | None = None) -> dict:
    if api_type not in AI_API_TYPES:
        raise ValueError("invalid api_type")
    if kind not in ("local", "remote"):
        raise ValueError("invalid kind")
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO ai_providers (name, kind, api_type, base_url, enabled, created_at) "
            "VALUES (?, ?, ?, ?, 1, ?)",
            (name.strip(), kind, api_type, base_url.strip().rstrip("/"), utc_now()),
        )
        row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _provider_dict(row)
    finally:
        conn.close()


def get_ai_provider(provider_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (provider_id,)).fetchone()
        return _provider_dict(row) if row else None
    finally:
        conn.close()


def list_ai_providers(db_path: str | None = None) -> list[dict]:
    """Providers with their models nested (admin view)."""
    conn = get_db(db_path)
    try:
        out = []
        for p in conn.execute("SELECT * FROM ai_providers ORDER BY id").fetchall():
            d = _provider_dict(p)
            d["models"] = [
                _model_dict(m) for m in conn.execute(
                    "SELECT * FROM ai_models WHERE provider_id = ? ORDER BY id", (p["id"],)
                ).fetchall()
            ]
            out.append(d)
        return out
    finally:
        conn.close()


def update_ai_provider(provider_id: int, name: str | None = None, base_url: str | None = None,
                       enabled: bool | None = None, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        sets, args = [], []
        if name is not None:
            sets.append("name = ?"); args.append(name.strip())
        if base_url is not None:
            sets.append("base_url = ?"); args.append(base_url.strip().rstrip("/"))
        if enabled is not None:
            sets.append("enabled = ?"); args.append(1 if enabled else 0)
        if sets:
            conn.execute(f"UPDATE ai_providers SET {', '.join(sets)} WHERE id = ?", (*args, provider_id))
        row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (provider_id,)).fetchone()
        return _provider_dict(row) if row else None
    finally:
        conn.close()


def delete_ai_provider(provider_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        cur = conn.execute("DELETE FROM ai_providers WHERE id = ?", (provider_id,))
        return cur.rowcount > 0
    finally:
        conn.close()


def add_ai_model(provider_id: int, model: str, label: str | None = None,
                 roles=("admin", "editor"), is_default: bool = False,
                 db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        if is_default:
            conn.execute("UPDATE ai_models SET is_default = 0")
        has_any = conn.execute("SELECT 1 FROM ai_models LIMIT 1").fetchone()
        cur = conn.execute(
            "INSERT INTO ai_models (provider_id, model, label, roles, is_default, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (provider_id, model.strip(), (label or model).strip(), _clean_roles(roles),
             1 if (is_default or not has_any) else 0, utc_now()),
        )
        return _model_dict(conn.execute("SELECT * FROM ai_models WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def get_ai_model(model_id: int, db_path: str | None = None) -> dict | None:
    """Model + provider data (`provider_` prefix), to run a call."""
    conn = get_db(db_path)
    try:
        row = conn.execute(
            """SELECT m.*, p.name AS provider_name, p.kind AS provider_kind,
                      p.api_type AS provider_api_type, p.base_url AS provider_base_url,
                      p.enabled AS provider_enabled
               FROM ai_models m JOIN ai_providers p ON p.id = m.provider_id WHERE m.id = ?""",
            (model_id,),
        ).fetchone()
        if not row:
            return None
        d = _model_dict(row)
        d["provider_enabled"] = bool(row["provider_enabled"])
        return d
    finally:
        conn.close()


def update_ai_model(model_id: int, label: str | None = None, roles=None,
                    is_default: bool | None = None, enabled: bool | None = None,
                    db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        sets, args = [], []
        if label is not None:
            sets.append("label = ?"); args.append(label.strip())
        if roles is not None:
            sets.append("roles = ?"); args.append(_clean_roles(roles))
        if enabled is not None:
            sets.append("enabled = ?"); args.append(1 if enabled else 0)
        if is_default:
            conn.execute("UPDATE ai_models SET is_default = 0")
            sets.append("is_default = 1")
        elif is_default is False:
            sets.append("is_default = 0")
        if sets:
            conn.execute(f"UPDATE ai_models SET {', '.join(sets)} WHERE id = ?", (*args, model_id))
        row = conn.execute("SELECT * FROM ai_models WHERE id = ?", (model_id,)).fetchone()
        return _model_dict(row) if row else None
    finally:
        conn.close()


def delete_ai_model(model_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM ai_models WHERE id = ?", (model_id,)).rowcount > 0
    finally:
        conn.close()


def list_ai_models_for_role(role: str, db_path: str | None = None) -> list[dict]:
    """Models a role can use (model and provider active). Default first."""
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            """SELECT m.id, m.model, m.label, m.roles, m.is_default,
                      p.name AS provider, p.kind
               FROM ai_models m JOIN ai_providers p ON p.id = m.provider_id
               WHERE m.enabled = 1 AND p.enabled = 1
               ORDER BY m.is_default DESC, p.id, m.id"""
        ).fetchall()
        out = []
        for r in rows:
            roles = [x for x in r["roles"].split(",") if x]
            if role in roles:
                out.append({"id": r["id"], "model": r["model"], "label": r["label"],
                            "provider": r["provider"], "kind": r["kind"],
                            "is_default": bool(r["is_default"])})
        return out
    finally:
        conn.close()


def ensure_default_ai_provider(base_url: str, default_model: str = "",
                               db_path: str | None = None) -> None:
    """First startup: points to the compose Ollama (only if there is no provider)."""
    if not base_url:
        return
    conn = get_db(db_path)
    try:
        if conn.execute("SELECT 1 FROM ai_providers LIMIT 1").fetchone():
            return
    finally:
        conn.close()
    prov = create_ai_provider("Ollama (local)", "ollama", base_url, "local", db_path)
    if default_model:
        add_ai_model(prov["id"], default_model, default_model, is_default=True, db_path=db_path)


# ── AI conversations (isolated per user) ───────────────────────────────────
# Every read requires the user_id: another user's conversation simply "does not exist".

def create_ai_conversation(user_id: int, title: str, db_path: str | None = None) -> dict:
    now = utc_now()
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO ai_conversations (user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (user_id, title.strip()[:120] or "Conversa", now, now),
        )
        return dict(conn.execute("SELECT * FROM ai_conversations WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def list_ai_conversations(user_id: int, limit: int = 50, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM ai_conversations WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_ai_conversation(conv_id: int, user_id: int, db_path: str | None = None) -> dict | None:
    """Conversation with messages; None if it does not exist OR is not the user's."""
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM ai_conversations WHERE id = ? AND user_id = ?", (conv_id, user_id)
        ).fetchone()
        if not row:
            return None
        conv = dict(row)
        msgs = []
        for m in conn.execute(
            "SELECT * FROM ai_messages WHERE conversation_id = ? ORDER BY id", (conv_id,)
        ).fetchall():
            d = dict(m)
            d["sources"] = json.loads(d["sources"]) if d.get("sources") else []
            msgs.append(d)
        conv["messages"] = msgs
        return conv
    finally:
        conn.close()


def add_ai_message(conv_id: int, role: str, content: str, model_id: int | None = None,
                   sources: list | None = None, db_path: str | None = None) -> None:
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute(
            "INSERT INTO ai_messages (conversation_id, role, content, model_id, sources, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (conv_id, role, content, model_id, json.dumps(sources) if sources else None, now),
        )
        conn.execute("UPDATE ai_conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
    finally:
        conn.close()


USER_PREF_KEYS = ("debug", "assistant")     # on/off (values "0"/"1")
# closed-list choices; the themes are those of THEMES in web/static/shell.js and the languages those of i18n.js
USER_PREF_CHOICES = {
    "theme": ("auto", "grafite", "lago", "ameixa", "claro", "estudio", "contraste", "sepia", "papel"),
    "lang": ("pt", "en", "es"),
    # sort order chosen in each Library menu (same list as SORTS in library.js)
    **{f"sort_{section}": ("name", "-name", "-created", "created", "-duration", "duration", "-size", "size",
                           "-resolution", "resolution") for section in ("todos", "videos", "audios", "imagens")},
}


def valid_user_pref(key: str, value) -> bool:
    if key in USER_PREF_KEYS:
        return isinstance(value, bool)
    return value in USER_PREF_CHOICES.get(key, ())


def get_user_prefs(user_id: int, db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT key, value FROM user_prefs WHERE user_id = ?", (user_id,)).fetchall()
        saved = {r["key"]: r["value"] for r in rows}
        return {"debug": saved.get("debug") == "1", "assistant": saved.get("assistant") != "0",
                **{k: saved.get(k) for k in USER_PREF_CHOICES}}      # None = the person never chose
    finally:
        conn.close()


def set_user_pref(user_id: int, key: str, value: bool | str, db_path: str | None = None) -> None:
    if not valid_user_pref(key, value):
        raise ValueError("invalid pref")
    conn = get_db(db_path)
    try:
        conn.execute(
            "INSERT INTO user_prefs (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
            (user_id, key, value if key in USER_PREF_CHOICES else "1" if value else "0"),
        )
    finally:
        conn.close()


_METRIC_COLS = ("user_id", "kind", "status", "model_id", "model", "conversation_id", "total_ms", "ttft_ms",
                "prompt_tokens", "completion_tokens", "tokens_per_sec", "estimated", "calls", "queue_busy")


def add_ai_metric(m: dict, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute(
            f"INSERT INTO ai_metrics (created_at, {', '.join(_METRIC_COLS)}) "
            f"VALUES (?, {', '.join('?' * len(_METRIC_COLS))})",
            (utc_now(), *[(m.get(c) or 0) if c in ("estimated", "calls", "queue_busy") else m.get(c) for c in _METRIC_COLS]),
        )
    finally:
        conn.close()


def list_ai_metrics(limit: int = 200, since: str | None = None, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        where, args = ("WHERE created_at >= ?", [since]) if since else ("", [])
        rows = conn.execute(
            f"SELECT * FROM ai_metrics {where} ORDER BY id DESC LIMIT ?", (*args, max(1, min(limit, 5000)))
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def delete_ai_conversation(conv_id: int, user_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        cur = conn.execute("DELETE FROM ai_conversations WHERE id = ? AND user_id = ?", (conv_id, user_id))
        return cur.rowcount > 0
    finally:
        conn.close()


# ── AI skills (imported instructions; execution in shared/skills.py) ─────────

def _skill_dict(row: sqlite3.Row, full: bool = False) -> dict:
    d = dict(row)
    d["has_scripts"] = bool(d["has_scripts"])
    d["files"] = json.loads(d.get("files") or "[]")
    scripts = json.loads(d.get("script_files") or "{}")
    d["scripts"] = sorted(scripts)               # names of the scripts executable in the sandbox
    if full:
        d["script_files"] = scripts              # content: only in the detail (admin review)
    else:
        d.pop("script_files", None)
    d["roles"] = [r for r in (d.get("roles") or "").split(",") if r]
    if not full:
        d.pop("original_body", None)
    return d


def create_ai_skill(name: str, description: str, body: str, license: str = "", source: str = "paste",
                    source_url: str = "", has_scripts: bool = False, files: list | None = None,
                    script_files: dict | None = None, db_path: str | None = None) -> dict:
    now = utc_now()
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO ai_skills (name, description, license, source, source_url, body, original_body, "
            "has_scripts, files, script_files, status, roles, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'admin,editor', ?, ?)",
            (name, description, license, source, source_url, body, body, int(has_scripts),
             json.dumps(files or []), json.dumps(script_files or {}), now, now),
        )
        row = conn.execute("SELECT * FROM ai_skills WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _skill_dict(row, full=True)
    finally:
        conn.close()


def get_ai_skill(skill_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM ai_skills WHERE id = ?", (skill_id,)).fetchone()
        return _skill_dict(row, full=True) if row else None
    finally:
        conn.close()


def list_ai_skills(role: str | None = None, db_path: str | None = None) -> list[dict]:
    """Without `role`: all of them (admin). With `role`: only the active ones allowed for the role."""
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM ai_skills ORDER BY name").fetchall()
        out = [_skill_dict(r) for r in rows]
        if role is not None:
            out = [s for s in out if s["status"] == "active" and role in s["roles"]]
        return out
    finally:
        conn.close()


def update_ai_skill(skill_id: int, description: str | None = None, body: str | None = None,
                    roles=None, status: str | None = None, db_path: str | None = None) -> dict | None:
    sets, args = [], []
    if description is not None:
        sets.append("description = ?"); args.append(description)
    if body is not None:
        sets.append("body = ?"); args.append(body)
    if roles is not None:
        sets.append("roles = ?"); args.append(_clean_roles(roles))
    if status is not None:
        sets.append("status = ?"); args.append(status)
    conn = get_db(db_path)
    try:
        if sets:
            sets.append("updated_at = ?"); args.append(utc_now())
            conn.execute(f"UPDATE ai_skills SET {', '.join(sets)} WHERE id = ?", (*args, skill_id))
        row = conn.execute("SELECT * FROM ai_skills WHERE id = ?", (skill_id,)).fetchone()
        return _skill_dict(row, full=True) if row else None
    finally:
        conn.close()


def delete_ai_skill(skill_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM ai_skills WHERE id = ?", (skill_id,)).rowcount > 0
    finally:
        conn.close()


def count_running_jobs(db_path: str | None = None) -> int:
    """Indexing jobs in progress (used to warn that the local AI may be slow)."""
    conn = get_db(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'running'").fetchone()[0]
    finally:
        conn.close()


# ── Videos catalog ────────────────────────────────────────────────────────────

def upsert_video(
    *,
    raw_path: str,
    play_path: str | None = None,
    folder: str = "",
    name: str,
    duration: float | None = None,
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    size_bytes: int | None = None,
    primary_lang: str = "pt-BR",
    created_by: int | None = None,
    db_path: str | None = None,
) -> dict:
    now = utc_now()
    play_path = play_path or raw_path
    conn = get_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO videos (
                raw_path, play_path, folder, name, duration, width, height, fps,
                size_bytes, primary_lang, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(raw_path) DO UPDATE SET
                play_path = COALESCE(excluded.play_path, videos.play_path),
                folder = excluded.folder,
                name = excluded.name,
                duration = COALESCE(excluded.duration, videos.duration),
                width = COALESCE(excluded.width, videos.width),
                height = COALESCE(excluded.height, videos.height),
                fps = COALESCE(excluded.fps, videos.fps),
                size_bytes = COALESCE(excluded.size_bytes, videos.size_bytes),
                primary_lang = COALESCE(excluded.primary_lang, videos.primary_lang),
                updated_at = excluded.updated_at
            """,
            (
                raw_path, play_path, folder, name, duration, width, height, fps,
                size_bytes, primary_lang, created_by, now, now,
            ),
        )
        _ensure_collection(conn, folder, created_by)
        row = conn.execute("SELECT * FROM videos WHERE raw_path = ?", (raw_path,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_video_play_path(video_id: int, play_path: str, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute(
            "UPDATE videos SET play_path = ?, updated_at = ? WHERE id = ?",
            (play_path, utc_now(), video_id),
        )
    finally:
        conn.close()


def get_video_by_id(video_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_video_by_path(path: str, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM videos WHERE play_path = ? OR raw_path = ? LIMIT 1",
            (path, path),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_catalog_videos(db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT v.*,
                   j.id AS latest_job_id,
                   j.status AS job_status,
                   j.progress_pct AS job_progress,
                   j.current_step AS job_current_step
            FROM videos v
            LEFT JOIN jobs j ON j.id = (
                SELECT j2.id FROM jobs j2 WHERE j2.video_id = v.id
                  AND NOT EXISTS (SELECT 1 FROM job_steps s WHERE s.job_id = j2.id
                                  AND (s.step_type LIKE 'edit:%' OR s.step_type LIKE 'conv:%' OR s.step_type = 'speakers'))
                ORDER BY j2.id DESC LIMIT 1
            )
            ORDER BY v.folder ASC, v.name ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── Jobs & Steps ──────────────────────────────────────────────────────────────

def build_steps_for_options(options: dict[str, Any]) -> list[tuple[str, str]]:
    """Build ordered (step_type, label) pairs from job options."""
    steps: list[tuple[str, str]] = []
    if options.get("edit_plan_id"):   # approved edit job: a single step, nothing to reindex
        return [(f"edit:{int(options['edit_plan_id'])}", "Editing video (approved plan)")]
    if options.get("speakers"):       # on demand: only separate the voices, nothing to reindex
        return [("speakers", "Identifying speakers")]
    if options.get("conversion_ids"):   # converter: one step per output, in the requested order, without reindexing
        return [(f"conv:{int(i)}", f"Converting ({name})") for i, name in
                zip(options["conversion_ids"], options.get("conversion_names") or options["conversion_ids"])]
    primary_lang = options.get("primary_lang", "pt-BR")
    extra_langs = [
        l for l in options.get("extra_langs", [])
        if l in SUPPORTED_LANGUAGES and l != primary_lang
    ]

    # 1. Conversions: one step per chosen profile (options.conversions keeps the copy of the settings)
    for i, c in enumerate(options.get("conversions") or []):
        steps.append((f"convert:{i}", f"Converting video ({c['name']})"))

    # Old API: fixed resolutions generated from RAW
    resolutions = options.get("resolutions") or []
    # Keep deterministic order: proxy first (720p or 1080p) so playback is ready quickly
    order_pref = ["720p", "1080p", "4k"]
    ordered_res = [r for r in order_pref if r in resolutions] + [
        r for r in resolutions if r not in order_pref and r != "RAW"
    ]
    for res in ordered_res:
        steps.append((f"transcode:{res}", f"Converting video ({res})"))

    # 2. Subtitles (Whisper) + translations
    if options.get("generate_subtitles", True):
        steps.append((f"subtitle:{primary_lang}", f"Generating subtitles ({primary_lang})"))
        for lang in extra_langs:
            steps.append((f"translate_sub:{lang}", f"Translating subtitles ({lang})"))

    # 3. Scenes (Ollama / LLaVA) + translations
    if options.get("generate_scenes", True):
        steps.append((f"scenes:{primary_lang}", f"Describing scenes ({primary_lang})"))
        for lang in extra_langs:
            steps.append((f"translate_scenes:{lang}", f"Translating scenes ({lang})"))

    return steps


def create_job(
    *,
    video_id: int,
    created_by: int | None,
    options: dict[str, Any],
    priority: int = 5,
    db_path: str | None = None,
) -> dict:
    now = utc_now()
    from shared.media import is_audio, is_image      # here: media imports this module
    video = get_video_by_id(video_id, db_path=db_path)
    if video and is_audio(video["raw_path"]) and not options.get("edit_plan_id"):
        options = {**options, "generate_scenes": False, "resolutions": [], "conversions": []}
    if video and is_image(video["raw_path"]):          # an image has nothing to process
        options = {**options, "generate_subtitles": False, "generate_scenes": False, "resolutions": [],
                   "conversions": [], "extra_langs": []}
    steps = build_steps_for_options(options)
    initial_status = "queued" if steps else "completed"
    initial_progress = 0.0 if steps else 100.0

    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """
            INSERT INTO jobs (
                video_id, created_by, status, priority, options_json,
                progress_pct, current_step, created_at, updated_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                video_id,
                created_by,
                initial_status,
                int(priority),
                json.dumps(options, ensure_ascii=False),
                initial_progress,
                steps[0][1] if steps else None,
                now,
                now,
                now if not steps else None,
            ),
        )
        job_id = cur.lastrowid
        for idx, (step_type, label) in enumerate(steps):
            conn.execute(
                """
                INSERT INTO job_steps (
                    job_id, step_order, step_type, label, status,
                    progress_pct, checkpoint_json, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', 0.0, '{}', ?)
                """,
                (job_id, idx, step_type, label, now),
            )
        conn.execute("COMMIT")
        return get_job_detail(job_id, db_path=db_path)
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def get_job_detail(job_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute(
            """
            SELECT j.*, v.name AS video_name, v.folder AS video_folder,
                   v.raw_path, v.play_path, v.duration, v.width, v.height,
                   u.email AS created_by_email, u.name AS created_by_name
            FROM jobs j
            JOIN videos v ON v.id = j.video_id
            LEFT JOIN users u ON u.id = j.created_by
            WHERE j.id = ?
            """,
            (job_id,),
        ).fetchone()
        if not row:
            return None
        steps = conn.execute(
            "SELECT * FROM job_steps WHERE job_id = ? ORDER BY step_order ASC",
            (job_id,),
        ).fetchall()
        d = dict(row)
        d["options"] = json.loads(d.pop("options_json") or "{}")
        d["steps"] = [
            {
                **dict(s),
                "checkpoint": json.loads(s["checkpoint_json"] or "{}"),
            }
            for s in steps
        ]
        for s in d["steps"]:
            s.pop("checkpoint_json", None)
        return d
    finally:
        conn.close()


def list_jobs(
    *,
    status: str | None = None,
    video_id: int | None = None,
    created_by: int | None = None,
    limit: int = 100,
    db_path: str | None = None,
) -> list[dict]:
    conn = get_db(db_path)
    try:
        clauses, params = [], []
        if created_by is not None:
            clauses.append("j.created_by = ?")
            params.append(created_by)
        if status:
            clauses.append("j.status = ?")
            params.append(status)
        if video_id is not None:
            clauses.append("j.video_id = ?")
            params.append(video_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = conn.execute(
            f"""
            SELECT j.*, v.name AS video_name, v.folder AS video_folder,
                   v.raw_path, v.play_path, v.duration,
                   u.email AS created_by_email, u.name AS created_by_name
            FROM jobs j
            JOIN videos v ON v.id = j.video_id
            LEFT JOIN users u ON u.id = j.created_by
            {where}
            ORDER BY
                CASE j.status
                    WHEN 'running' THEN 0
                    WHEN 'queued' THEN 1
                    WHEN 'paused' THEN 2
                    WHEN 'canceling' THEN 3
                    WHEN 'failed' THEN 4
                    ELSE 5
                END,
                j.priority DESC,
                j.created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        job_ids = [r["id"] for r in rows]
        steps_by_job: dict[int, list[dict]] = {jid: [] for jid in job_ids}
        if job_ids:
            placeholders = ",".join("?" for _ in job_ids)
            srows = conn.execute(
                f"SELECT * FROM job_steps WHERE job_id IN ({placeholders}) ORDER BY step_order ASC",
                job_ids,
            ).fetchall()
            for s in srows:
                sd = dict(s)
                sd["checkpoint"] = json.loads(sd.pop("checkpoint_json") or "{}")
                steps_by_job[s["job_id"]].append(sd)

        out = []
        for r in rows:
            d = dict(r)
            d["options"] = json.loads(d.pop("options_json") or "{}")
            d["steps"] = steps_by_job.get(d["id"], [])
            out.append(d)
        return out
    finally:
        conn.close()


def get_latest_job_for_video_path(video_path: str, db_path: str | None = None) -> dict | None:
    video = get_video_by_path(video_path, db_path=db_path)
    if not video:
        return None
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM jobs j WHERE video_id = ? AND NOT EXISTS "
            "(SELECT 1 FROM job_steps s WHERE s.job_id = j.id AND (s.step_type LIKE 'edit:%' OR s.step_type LIKE 'conv:%' OR s.step_type = 'speakers')) "
            "ORDER BY id DESC LIMIT 1",
            (video["id"],),
        ).fetchone()
    finally:
        conn.close()
    return get_job_detail(row["id"], db_path=db_path) if row else None


# ── Worker queue operations (atomic + crash recovery) ─────────────────────────

def recover_stale_jobs(stale_seconds: int = 90, db_path: str | None = None) -> int:
    """Re-queue jobs stuck in 'running' after a crash or power loss.
    Preserves step checkpoints so work resumes where it stopped."""
    cutoff = (
        datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        stale = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'running' AND (heartbeat_at IS NULL OR heartbeat_at < ?)
            """,
            (cutoff,),
        ).fetchall()
        for r in stale:
            jid = r["id"]
            conn.execute(
                """
                UPDATE job_steps SET status = 'pending', updated_at = ?
                WHERE job_id = ? AND status = 'running'
                """,
                (now, jid),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'queued', worker_id = NULL, heartbeat_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (now, jid),
            )
        conn.execute("COMMIT")
        return len(stale)
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def claim_next_job(worker_id: str, max_concurrent: int = 1, db_path: str | None = None) -> dict | None:
    """Atomically claim the highest-priority queued job if capacity allows."""
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        running = conn.execute(
            "SELECT COUNT(*) AS cnt FROM jobs WHERE status = 'running'"
        ).fetchone()["cnt"]
        if running >= max_concurrent:
            conn.execute("COMMIT")
            return None
        candidate = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'queued'
            ORDER BY priority DESC, created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if not candidate:
            conn.execute("COMMIT")
            return None
        jid = candidate["id"]
        conn.execute(
            """
            UPDATE jobs
            SET status = 'running',
                worker_id = ?,
                heartbeat_at = ?,
                started_at = COALESCE(started_at, ?),
                error_message = NULL,
                updated_at = ?
            WHERE id = ? AND status = 'queued'
            """,
            (worker_id, now, now, now, jid),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return get_job_detail(jid, db_path=db_path)


def update_heartbeat(job_id: int, worker_id: str, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute(
            "UPDATE jobs SET heartbeat_at = ?, updated_at = ? WHERE id = ? AND worker_id = ?",
            (utc_now(), utc_now(), job_id, worker_id),
        )
    finally:
        conn.close()


def get_job_status(job_id: int, db_path: str | None = None) -> str | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return row["status"] if row else None
    finally:
        conn.close()


def update_step(
    step_id: int,
    *,
    status: str | None = None,
    progress_pct: float | None = None,
    checkpoint: dict | None = None,
    error_message: str | None = None,
    db_path: str | None = None,
) -> None:
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT job_id, label, started_at FROM job_steps WHERE id = ?", (step_id,)).fetchone()
        if not row:
            conn.execute("COMMIT")
            return
        fields = ["updated_at = ?"]
        params: list[Any] = [now]
        if status is not None:
            fields.append("status = ?")
            params.append(status)
            if status == "running" and not row["started_at"]:
                fields.append("started_at = ?")
                params.append(now)
            if status in ("completed", "failed", "skipped", "canceled"):
                fields.append("finished_at = ?")
                params.append(now)
        if progress_pct is not None:
            fields.append("progress_pct = ?")
            params.append(round(max(0.0, min(100.0, float(progress_pct))), 2))
        if checkpoint is not None:
            fields.append("checkpoint_json = ?")
            params.append(json.dumps(checkpoint, ensure_ascii=False))
        if error_message is not None:
            fields.append("error_message = ?")
            params.append(error_message)
        params.append(step_id)
        conn.execute(f"UPDATE job_steps SET {', '.join(fields)} WHERE id = ?", params)

        # Recompute overall job progress
        job_id = row["job_id"]
        all_steps = conn.execute(
            "SELECT status, progress_pct, label FROM job_steps WHERE job_id = ? ORDER BY step_order ASC",
            (job_id,),
        ).fetchall()
        active_steps = [s for s in all_steps if s["status"] != "skipped"]
        overall = (
            sum(s["progress_pct"] for s in active_steps) / len(active_steps)
            if active_steps
            else 100.0
        )
        running_step = next((s["label"] for s in all_steps if s["status"] == "running"), None)
        if not running_step:
            running_step = next((s["label"] for s in all_steps if s["status"] in ("pending", "paused")), None)
        conn.execute(
            "UPDATE jobs SET progress_pct = ?, current_step = ?, heartbeat_at = ?, updated_at = ? WHERE id = ?",
            (round(overall, 2), running_step, now, now, job_id),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def finalize_job(
    job_id: int,
    status: str,
    error_message: str | None = None,
    db_path: str | None = None,
) -> None:
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if status == "canceled":
            conn.execute(
                """
                UPDATE job_steps SET status = 'canceled', updated_at = ?
                WHERE job_id = ? AND status IN ('pending', 'running', 'paused')
                """,
                (now, job_id),
            )
        elif status == "paused":
            conn.execute(
                """
                UPDATE job_steps SET status = 'paused', updated_at = ?
                WHERE job_id = ? AND status = 'running'
                """,
                (now, job_id),
            )
        finished_at = now if status in ("completed", "failed", "canceled") else None
        progress = 100.0 if status == "completed" else None
        if progress is not None:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, worker_id = NULL,
                    progress_pct = 100.0, current_step = NULL,
                    finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, error_message, finished_at, now, job_id),
            )
        else:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, worker_id = NULL,
                    finished_at = COALESCE(?, finished_at), updated_at = ?
                WHERE id = ?
                """,
                (status, error_message, finished_at, now, job_id),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def control_job(job_id: int, action: str, priority: int | None = None, db_path: str | None = None) -> dict | None:
    """User actions: pause, resume, cancel, retry, priority."""
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            conn.execute("COMMIT")
            return None
        cur_status = row["status"]

        if action == "pause" and cur_status in ("queued", "running"):
            conn.execute("UPDATE jobs SET status = 'paused', updated_at = ? WHERE id = ?", (now, job_id))
        elif action == "resume" and cur_status == "paused":
            conn.execute(
                "UPDATE job_steps SET status = 'pending', updated_at = ? WHERE job_id = ? AND status = 'paused'",
                (now, job_id),
            )
            conn.execute(
                "UPDATE jobs SET status = 'queued', worker_id = NULL, updated_at = ? WHERE id = ?",
                (now, job_id),
            )
        elif action == "cancel" and cur_status in ("queued", "running", "paused"):
            if cur_status == "running":
                conn.execute("UPDATE jobs SET status = 'canceling', updated_at = ? WHERE id = ?", (now, job_id))
            else:
                conn.execute(
                    "UPDATE job_steps SET status = 'canceled', updated_at = ? WHERE job_id = ? AND status IN ('pending', 'paused')",
                    (now, job_id),
                )
                conn.execute(
                    "UPDATE jobs SET status = 'canceled', worker_id = NULL, finished_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, job_id),
                )
        elif action == "retry" and cur_status in ("failed", "canceled"):
            conn.execute(
                "UPDATE job_steps SET status = 'pending', error_message = NULL, updated_at = ? WHERE job_id = ? AND status IN ('failed', 'canceled')",
                (now, job_id),
            )
            conn.execute(
                "UPDATE jobs SET status = 'queued', error_message = NULL, finished_at = NULL, worker_id = NULL, updated_at = ? WHERE id = ?",
                (now, job_id),
            )
        elif action == "priority" and priority is not None:
            p = max(1, min(10, int(priority)))
            conn.execute("UPDATE jobs SET priority = ?, updated_at = ? WHERE id = ?", (p, now, job_id))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return get_job_detail(job_id, db_path=db_path)


# ── Chunked Uploads ───────────────────────────────────────────────────────────

def create_upload(
    *,
    upload_id: str,
    user_id: int | None,
    filename: str,
    target_folder: str,
    total_size: int,
    chunk_size: int,
    total_chunks: int,
    temp_path: str,
    db_path: str | None = None,
) -> dict:
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO uploads (
                id, user_id, filename, target_folder, total_size, chunk_size,
                total_chunks, received_chunks_json, temp_path, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, 'uploading', ?, ?)
            """,
            (
                upload_id, user_id, filename, target_folder, int(total_size),
                int(chunk_size), int(total_chunks), temp_path, now, now,
            ),
        )
        return get_upload(upload_id, db_path=db_path)
    finally:
        conn.close()


def get_upload(upload_id: str, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["received_chunks"] = json.loads(d.pop("received_chunks_json") or "[]")
        d["probe"] = json.loads(d.pop("probe_json")) if d.get("probe_json") else None
        return d
    finally:
        conn.close()


def delete_upload(upload_id: str, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
    finally:
        conn.close()


def mark_upload_chunk(upload_id: str, chunk_index: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT received_chunks_json FROM uploads WHERE id = ?", (upload_id,)).fetchone()
        if not row:
            conn.execute("COMMIT")
            return None
        chunks = set(json.loads(row["received_chunks_json"] or "[]"))
        chunks.add(int(chunk_index))
        conn.execute(
            "UPDATE uploads SET received_chunks_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(sorted(chunks)), utc_now(), upload_id),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return get_upload(upload_id, db_path=db_path)


def complete_upload_record(
    upload_id: str,
    raw_path: str,
    probe: dict | None = None,
    db_path: str | None = None,
) -> dict | None:
    conn = get_db(db_path)
    try:
        conn.execute(
            """
            UPDATE uploads
            SET status = 'completed', raw_path = ?, probe_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (raw_path, json.dumps(probe) if probe else None, utc_now(), upload_id),
        )
    finally:
        conn.close()
    return get_upload(upload_id, db_path=db_path)


# ── Recipes (reusable edit requests) ─────────────────────────────────────────

def _recipe_dict(row, access: str = "owner") -> dict:
    d = dict(row)
    d["content"] = json.loads(d.get("content") or "{}")
    d["access"] = access
    return d


def _recipe_access(conn, recipe_id: int, user_id: int) -> tuple[sqlite3.Row | None, str | None]:
    """(row, access) of the user: 'owner' | 'edit' | 'use' | None. There is no 'admin sees everything': isolation per user."""
    row = conn.execute("SELECT * FROM ai_recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not row:
        return None, None
    if row["owner_id"] == user_id:
        return row, "owner"
    sh = conn.execute("SELECT access FROM ai_recipe_shares WHERE recipe_id = ? AND user_id = ?",
                      (recipe_id, user_id)).fetchone()
    return (row, sh["access"]) if sh else (row, None)


def _snapshot(conn, recipe_id: int, version: int, name: str, description: str, content: dict,
              note: str, user_id: int | None) -> None:
    conn.execute(
        "INSERT INTO ai_recipe_versions (recipe_id, version, name, description, content, note, created_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (recipe_id, version, name, description, json.dumps(content, ensure_ascii=False), note, user_id, utc_now()),
    )


def create_ai_recipe(owner_id: int, name: str, description: str = "", content: dict | None = None,
                     note: str = "", db_path: str | None = None) -> dict:
    now = utc_now()
    content = content or {}
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO ai_recipes (owner_id, name, description, content, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?, ?)",
            (owner_id, name, description, json.dumps(content, ensure_ascii=False), now, now),
        )
        _snapshot(conn, cur.lastrowid, 1, name, description, content, note, owner_id)
        row = conn.execute("SELECT * FROM ai_recipes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _recipe_dict(row)
    finally:
        conn.close()


def get_ai_recipe(recipe_id: int, user_id: int, db_path: str | None = None) -> dict | None:
    """None if it does not exist OR the user has no access (the caller answers 404 in both cases)."""
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or not access:
            return None
        d = _recipe_dict(row, access)
        d["owner_name"] = (get_user_by_id(row["owner_id"], db_path) or {}).get("name", "")
        return d
    finally:
        conn.close()


def list_ai_recipes(user_id: int, db_path: str | None = None) -> list[dict]:
    """My recipes + those shared with me."""
    conn = get_db(db_path)
    try:
        mine = conn.execute("SELECT * FROM ai_recipes WHERE owner_id = ? ORDER BY name COLLATE NOCASE",
                            (user_id,)).fetchall()
        shared = conn.execute(
            "SELECT r.*, s.access AS _access, u.name AS owner_name FROM ai_recipes r "
            "JOIN ai_recipe_shares s ON s.recipe_id = r.id AND s.user_id = ? "
            "JOIN users u ON u.id = r.owner_id ORDER BY r.name COLLATE NOCASE", (user_id,)).fetchall()
        out = [_recipe_dict(r) for r in mine]
        for r in shared:
            d = _recipe_dict(r, r["_access"])
            d.pop("_access", None)
            out.append(d)
        return out
    finally:
        conn.close()


def update_ai_recipe(recipe_id: int, user_id: int, name: str | None = None, description: str | None = None,
                     content: dict | None = None, note: str = "", db_path: str | None = None) -> dict | None:
    """Owner or whoever has 'edit'. Each real change saves a new version. None = no permission/does not exist."""
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or access not in ("owner", "edit"):
            return None
        new_name = row["name"] if name is None else name
        new_desc = row["description"] if description is None else description
        old_content = json.loads(row["content"] or "{}")
        new_content = old_content if content is None else content
        if (new_name, new_desc, new_content) != (row["name"], row["description"], old_content):
            version = row["version"] + 1
            conn.execute(
                "UPDATE ai_recipes SET name = ?, description = ?, content = ?, version = ?, updated_at = ? WHERE id = ?",
                (new_name, new_desc, json.dumps(new_content, ensure_ascii=False), version, utc_now(), recipe_id))
            _snapshot(conn, recipe_id, version, new_name, new_desc, new_content, note, user_id)
        return _recipe_dict(conn.execute("SELECT * FROM ai_recipes WHERE id = ?", (recipe_id,)).fetchone(), access)
    finally:
        conn.close()


def delete_ai_recipe(recipe_id: int, user_id: int, db_path: str | None = None) -> bool:
    """Owner only."""
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM ai_recipes WHERE id = ? AND owner_id = ?", (recipe_id, user_id)).rowcount > 0
    finally:
        conn.close()


def list_ai_recipe_versions(recipe_id: int, user_id: int, db_path: str | None = None) -> list[dict] | None:
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or not access:
            return None
        rows = conn.execute(
            "SELECT v.*, u.name AS author FROM ai_recipe_versions v LEFT JOIN users u ON u.id = v.created_by "
            "WHERE v.recipe_id = ? ORDER BY v.version DESC", (recipe_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["content"] = json.loads(d["content"] or "{}")
            out.append(d)
        return out
    finally:
        conn.close()


def restore_ai_recipe_version(recipe_id: int, user_id: int, version: int, db_path: str | None = None) -> dict | None:
    """Goes back to the content of an old version by creating a NEW version (history is never rewritten)."""
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or access not in ("owner", "edit"):
            return None
        v = conn.execute("SELECT * FROM ai_recipe_versions WHERE recipe_id = ? AND version = ?",
                         (recipe_id, version)).fetchone()
        if not v:
            return None
    finally:
        conn.close()
    return update_ai_recipe(recipe_id, user_id, name=v["name"], description=v["description"],
                            content=json.loads(v["content"] or "{}"), note=message("note_restored", version=version), db_path=db_path)


def duplicate_ai_recipe(recipe_id: int, user_id: int, name: str | None = None, db_path: str | None = None) -> dict | None:
    """Anyone with access copies it; the copy belongs to the user (no shares, version 1)."""
    src = get_ai_recipe(recipe_id, user_id, db_path)
    if not src:
        return None
    return create_ai_recipe(user_id, name or f"{src['name']} (copy)", src["description"], src["content"],
                            note=message("note_copied", id=recipe_id, version=src["version"]), db_path=db_path)


def get_ai_recipe_shares(recipe_id: int, user_id: int, db_path: str | None = None) -> list[dict] | None:
    """Only the owner sees/manages who has access."""
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or access != "owner":
            return None
        rows = conn.execute(
            "SELECT s.user_id, s.access, u.name, u.email FROM ai_recipe_shares s JOIN users u ON u.id = s.user_id "
            "WHERE s.recipe_id = ? ORDER BY u.name", (recipe_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def set_ai_recipe_shares(recipe_id: int, user_id: int, shares: list[dict], db_path: str | None = None) -> list[dict] | None:
    """Replaces the list of shares (owner only). Ignores the owner themselves and users that do not exist or are inactive."""
    conn = get_db(db_path)
    try:
        row, access = _recipe_access(conn, recipe_id, user_id)
        if not row or access != "owner":
            return None
        wanted = {}
        for s in shares:
            uid = int(s.get("user_id") or 0)
            acc = s.get("access") if s.get("access") in ("use", "edit") else "use"
            if uid and uid != user_id:
                wanted[uid] = acc
        valid = {r["id"] for r in conn.execute("SELECT id FROM users WHERE active = 1").fetchall()}
        conn.execute("DELETE FROM ai_recipe_shares WHERE recipe_id = ?", (recipe_id,))
        now = utc_now()
        for uid, acc in wanted.items():
            if uid in valid:
                conn.execute("INSERT INTO ai_recipe_shares (recipe_id, user_id, access, created_at) VALUES (?, ?, ?, ?)",
                             (recipe_id, uid, acc, now))
    finally:
        conn.close()
    return get_ai_recipe_shares(recipe_id, user_id, db_path)


# ── Edit plans (plan → approval → queue) ─────────────────────────────────────

_EDIT_SELECT = (
    "SELECT p.*, v.name AS video_name, v.duration AS video_duration, "
    "j.status AS job_status, j.progress_pct AS job_progress, j.error_message AS job_error, "
    "pv.play_path AS promoted_path, pv.name AS promoted_name "
    "FROM ai_edit_plans p JOIN videos v ON v.id = p.video_id LEFT JOIN jobs j ON j.id = p.job_id "
    "LEFT JOIN videos pv ON pv.id = p.promoted_video_id "
)


def _edit_dict(row) -> dict:
    d = dict(row)
    d["plan"] = json.loads(d.pop("plan_json"))
    return d


def create_edit_plan(user_id: int, video_id: int, plan: dict, instruction: str = "", recipe: dict | None = None,
                     model_id: int | None = None, db_path: str | None = None, *, origin: str = "ai",
                     title: str = "", model_name: str = "", prompt: dict | None = None,
                     proposal: dict | None = None, batch_id: str = "") -> dict:
    conn = get_db(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO ai_edit_plans (user_id, video_id, recipe_id, recipe_version, recipe_name, instruction, "
            "model_id, plan_json, created_at, origin, title, model_name, prompt_json, proposal_json, batch_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, video_id, recipe["id"] if recipe else None, recipe["version"] if recipe else None,
             recipe["name"] if recipe else "", instruction, model_id, json.dumps(plan, ensure_ascii=False), utc_now(),
             origin, title, model_name, json.dumps(prompt, ensure_ascii=False) if prompt else "",
             json.dumps(proposal, ensure_ascii=False) if proposal else "", batch_id))
        pid = cur.lastrowid
    finally:
        conn.close()
    return get_edit_plan(pid, user_id, db_path=db_path)


def get_edit_plan(plan_id: int, user_id: int | None, db_path: str | None = None) -> dict | None:
    """`user_id=None` only for the worker; the API always passes the user (someone else's plan = None)."""
    conn = get_db(db_path)
    try:
        sql, args = _EDIT_SELECT + "WHERE p.id = ?", [plan_id]
        if user_id is not None:
            sql += " AND p.user_id = ?"; args.append(user_id)
        row = conn.execute(sql, args).fetchone()
        return _edit_dict(row) if row else None
    finally:
        conn.close()


def list_edit_plans(user_id: int, limit: int = 50, db_path: str | None = None,
                    video_id: int | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        sql, args = _EDIT_SELECT + "WHERE p.user_id = ? AND p.status != 'discarded' ", [user_id]
        if video_id is not None:
            sql += "AND p.video_id = ? "; args.append(video_id)
        rows = conn.execute(sql + "ORDER BY p.id DESC LIMIT ?", (*args, limit)).fetchall()
        return [_edit_dict(r) for r in rows]
    finally:
        conn.close()


def adjust_edit_proposal(plan_id: int, user_id: int, plan: dict, db_path: str | None = None) -> None:
    """The person's adjustment before approving; `proposal_json` keeps what the model proposed."""
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE ai_edit_plans SET plan_json = ? WHERE id = ? AND user_id = ? AND status = 'proposed'",
                     (json.dumps(plan, ensure_ascii=False), plan_id, user_id))
    finally:
        conn.close()


def approve_edit_plan(plan_id: int, user_id: int, db_path: str | None = None) -> dict | None:
    """proposed -> approved and creates the job in the queue. Owner only; only once (approving again returns None)."""
    conn = get_db(db_path)
    try:
        n = conn.execute("UPDATE ai_edit_plans SET status = 'approved', approved_at = ? "
                         "WHERE id = ? AND user_id = ? AND status = 'proposed'", (utc_now(), plan_id, user_id)).rowcount
    finally:
        conn.close()
    if not n:
        return None
    plan = get_edit_plan(plan_id, user_id, db_path=db_path)
    try:
        job = create_job(video_id=plan["video_id"], created_by=user_id, options={"edit_plan_id": plan_id},
                         priority=5, db_path=db_path)
    except Exception:
        conn = get_db(db_path)
        try:
            conn.execute("UPDATE ai_edit_plans SET status = 'proposed', approved_at = NULL WHERE id = ?", (plan_id,))
        finally:
            conn.close()
        raise
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE ai_edit_plans SET job_id = ? WHERE id = ?", (job["id"], plan_id))
    finally:
        conn.close()
    return get_edit_plan(plan_id, user_id, db_path=db_path)


def set_edit_output(plan_id: int, output_path: str, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE ai_edit_plans SET output_path = ? WHERE id = ?", (output_path, plan_id))
    finally:
        conn.close()


def delete_edit_plan(plan_id: int, user_id: int, db_path: str | None = None) -> tuple[bool, str | None]:
    """(removed, path of the file to delete). Refuses while the job is queued/running."""
    plan = get_edit_plan(plan_id, user_id, db_path=db_path)
    if not plan or plan.get("job_status") in ("queued", "running", "paused", "canceling"):
        return False, None
    conn = get_db(db_path)
    try:
        conn.execute("DELETE FROM ai_edit_plans WHERE id = ? AND user_id = ?", (plan_id, user_id))
    finally:
        conn.close()
    return True, plan.get("output_path")


def claim_edit_output(plan_id: int, output_path: str, db_path: str | None = None) -> bool:
    """Takes the file off the cut before moving it: two clicks do not promote the same file."""
    conn = get_db(db_path)
    try:
        return bool(conn.execute("UPDATE ai_edit_plans SET output_path = NULL WHERE id = ? AND output_path = ?",
                                 (plan_id, output_path)).rowcount)
    finally:
        conn.close()


def link_promoted_video(plan_id: int, video_id: int, source_video_id: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE videos SET source_video_id = ? WHERE id = ?", (source_video_id, video_id))
        conn.execute("UPDATE ai_edit_plans SET promoted_video_id = ? WHERE id = ?", (video_id, plan_id))
    finally:
        conn.close()


def get_video_lineage(video_id: int, db_path: str | None = None) -> dict:
    """Source and derivatives of a video (they belong to the archive, visible to everyone; the cut itself remains private)."""
    conn = get_db(db_path)
    try:
        cols = "SELECT c.name AS name, c.play_path AS video_path FROM videos c "
        source = conn.execute(cols + "JOIN videos v ON v.source_video_id = c.id WHERE v.id = ?", (video_id,)).fetchone()
        derived = conn.execute(cols + "WHERE c.source_video_id = ? AND c.id NOT IN (SELECT video_id FROM derived_items) "
                               "ORDER BY c.id", (video_id,)).fetchall()
        return {"source": dict(source) if source else None, "derived": [dict(r) for r in derived]}
    finally:
        conn.close()


# ── Downloads (Downloader: yt-dlp in the `downloader` service) ───────────────

_DOWNLOAD_FIELDS = {"title", "site", "progress_pct", "speed_bps"}


def _download_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    d = dict(row)
    d["options"] = json.loads(d.pop("options_json"))
    ids = json.loads(d.pop("video_ids"))
    d["videos"] = []
    if ids:
        marks = ",".join("?" * len(ids))
        d["videos"] = [dict(r) for r in conn.execute(
            f"SELECT id, name, play_path, folder FROM videos WHERE id IN ({marks}) ORDER BY id", ids).fetchall()]
        # most recent indexing job of each video (the editing one does not count) and the step it is on
        jobs = {r["video_id"]: dict(r) for r in conn.execute(
            f"""SELECT j.video_id, j.id, j.status, j.progress_pct,
                       (SELECT s.step_type FROM job_steps s WHERE s.job_id = j.id
                          AND s.status NOT IN ('completed','skipped') ORDER BY s.step_order LIMIT 1) AS step,
                       NOT EXISTS (SELECT 1 FROM job_steps s WHERE s.job_id = j.id
                          AND s.status NOT IN ('completed','skipped')
                          AND s.step_type NOT LIKE 'convert:%' AND s.step_type NOT LIKE 'transcode:%') AS indexed
                FROM jobs j WHERE j.id IN (
                    SELECT MAX(id) FROM jobs WHERE video_id IN ({marks})
                      AND json_extract(options_json, '$.edit_plan_id') IS NULL
                      AND json_extract(options_json, '$.conversion_ids') IS NULL GROUP BY video_id)""", ids).fetchall()}
        for v in d["videos"]:
            v["job"] = jobs.get(v["id"])
            if v["job"]:
                v["job"].pop("video_id")
                v["job"]["indexed"] = bool(v["job"]["indexed"])
    return d


def create_download(user_id: int, url: str, options: dict, db_path: str | None = None) -> tuple[dict, bool]:
    """Queues the URL. If the same user already has it active, returns the existing one (created=False)."""
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM downloads WHERE user_id = ? AND url = ? AND status IN ('queued','running')",
            (user_id, url)).fetchone()
        created = row is None
        if created:
            now = utc_now()
            cur = conn.execute(
                "INSERT INTO downloads (user_id, url, options_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, url, json.dumps(options, ensure_ascii=False), now, now))
            row = conn.execute("SELECT * FROM downloads WHERE id = ?", (cur.lastrowid,)).fetchone()
        conn.execute("COMMIT")
        return _download_dict(conn, row), created
    finally:
        conn.close()


def get_download(download_id: int, user_id: int | None, db_path: str | None = None) -> dict | None:
    """`user_id=None` only for the worker; the API always passes the user (someone else's download = None)."""
    conn = get_db(db_path)
    try:
        sql, args = "SELECT * FROM downloads WHERE id = ?", [download_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
        return _download_dict(conn, row) if row else None
    finally:
        conn.close()


def list_downloads(user_id: int, limit: int = 50, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM downloads WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                            (user_id, limit)).fetchall()
        return [_download_dict(conn, r) for r in rows]
    finally:
        conn.close()


def claim_next_download(db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute(
            "UPDATE downloads SET status = 'running', progress_pct = 0, started_at = ?, finished_at = NULL, "
            "updated_at = ? WHERE id = (SELECT id FROM downloads WHERE status = 'queued' ORDER BY id LIMIT 1) "
            "RETURNING *", (utc_now(), utc_now())).fetchone()
        return _download_dict(conn, row) if row else None
    finally:
        conn.close()


def requeue_running_downloads(db_path: str | None = None) -> int:
    """On service startup (there is a single downloader): whatever stayed 'running' was interrupted."""
    conn = get_db(db_path)
    try:
        return conn.execute("UPDATE downloads SET status = 'queued', updated_at = ? WHERE status = 'running'",
                            (utc_now(),)).rowcount
    finally:
        conn.close()


def update_download(download_id: int, db_path: str | None = None, **fields) -> None:
    fields = {k: v for k, v in fields.items() if k in _DOWNLOAD_FIELDS}
    if not fields:
        return
    conn = get_db(db_path)
    try:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE downloads SET {sets}, updated_at = ? WHERE id = ?",
                     (*fields.values(), utc_now(), download_id))
    finally:
        conn.close()


def finish_download(download_id: int, status: str, video_ids: list[int] | None = None, error_code: str | None = None,
                    error_message: str | None = None, db_path: str | None = None) -> bool:
    """Closes a running download; does not overwrite a cancellation made midway."""
    conn = get_db(db_path)
    try:
        return conn.execute(
            "UPDATE downloads SET status = ?, video_ids = ?, error_code = ?, error_message = ?, speed_bps = NULL, "
            "progress_pct = CASE WHEN ? = 'completed' THEN 100 ELSE progress_pct END, finished_at = ?, updated_at = ? "
            "WHERE id = ? AND status = 'running'",
            (status, json.dumps(video_ids or []), error_code, error_message, status, utc_now(), utc_now(),
             download_id)).rowcount > 0
    finally:
        conn.close()


def cancel_download(download_id: int, user_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute(
            "UPDATE downloads SET status = 'canceled', speed_bps = NULL, finished_at = ?, updated_at = ? "
            "WHERE id = ? AND user_id = ? AND status IN ('queued','running')",
            (utc_now(), utc_now(), download_id, user_id)).rowcount > 0
    finally:
        conn.close()


def retry_download(download_id: int, user_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute(
            "UPDATE downloads SET status = 'queued', progress_pct = 0, error_code = NULL, error_message = NULL, "
            "updated_at = ? WHERE id = ? AND user_id = ? AND status IN ('failed','canceled')",
            (utc_now(), download_id, user_id)).rowcount > 0
    finally:
        conn.close()


def delete_download(download_id: int, user_id: int, db_path: str | None = None) -> bool:
    """Removes from the list. Already downloaded videos stay in the archive."""
    conn = get_db(db_path)
    try:
        return conn.execute(
            "DELETE FROM downloads WHERE id = ? AND user_id = ? AND status NOT IN ('queued','running')",
            (download_id, user_id)).rowcount > 0
    finally:
        conn.close()


# ── Conversion profiles and generated files ──────────────────────────────────

def _profile_dict(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "system": row["owner_id"] is None, "spec": json.loads(row["spec_json"])}


def list_conversion_profiles(user_id: int, db_path: str | None = None) -> list[dict]:
    """System ones first, then the user's."""
    conn = get_db(db_path)
    try:
        return [_profile_dict(r) for r in conn.execute(
            "SELECT * FROM conversion_profiles WHERE owner_id IS NULL OR owner_id = ? "
            "ORDER BY owner_id IS NOT NULL, CASE WHEN owner_id IS NULL THEN id END, name COLLATE NOCASE", (user_id,)).fetchall()]
    finally:
        conn.close()


def get_conversion_profile(profile_id: int, user_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute("SELECT * FROM conversion_profiles WHERE id = ? AND (owner_id IS NULL OR owner_id = ?)",
                           (profile_id, user_id)).fetchone()
        return _profile_dict(row) if row else None
    finally:
        conn.close()


def create_conversion_profile(user_id: int, name: str, spec: dict, db_path: str | None = None) -> dict:
    now = utc_now()
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        n = conn.execute("SELECT COUNT(*) FROM conversion_profiles WHERE owner_id = ?", (user_id,)).fetchone()[0]
        if n >= conversion.MAX_PROFILES_PER_USER:
            conn.execute("ROLLBACK")
            raise conversion.ConversionError("too_many_profiles")
        cur = conn.execute("INSERT INTO conversion_profiles (owner_id, name, spec_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                           (user_id, name, json.dumps(spec), now, now))
        conn.execute("COMMIT")
        return {"id": cur.lastrowid, "name": name, "system": False, "spec": spec}
    finally:
        conn.close()


def update_conversion_profile(profile_id: int, user_id: int, name: str, spec: dict, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE conversion_profiles SET name = ?, spec_json = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
                     (name, json.dumps(spec), utc_now(), profile_id, user_id))
    finally:
        conn.close()
    return get_conversion_profile(profile_id, user_id, db_path=db_path)


def delete_conversion_profile(profile_id: int, user_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM conversion_profiles WHERE id = ? AND owner_id = ?",
                            (profile_id, user_id)).rowcount > 0
    finally:
        conn.close()


def resolve_conversions(profile_ids: Any, user_id: int, db_path: str | None = None) -> list[dict]:
    """Chosen ids → copies for the job. A profile that does not exist or is someone else's is an error, never silently ignored.
    An item can be `{name, spec}`: a one-off adjustment, without saving a profile."""
    if not isinstance(profile_ids, list) or any(type(i) not in (int, dict) for i in profile_ids):
        raise conversion.ConversionError("profiles_invalid")
    ids = list(dict.fromkeys(i for i in profile_ids if type(i) is int))
    custom = [{"id": None, "name": conversion.clean_name(i.get("name")), "spec": conversion.clean_spec(i.get("spec"))}
              for i in profile_ids if type(i) is dict]
    if len(ids) + len(custom) > conversion.MAX_PER_VIDEO:
        raise conversion.ConversionError("too_many_profiles")
    profiles = [get_conversion_profile(i, user_id, db_path=db_path) for i in ids]
    if not all(profiles):
        raise conversion.ConversionError("profile_not_found")
    return conversion.snapshot(profiles + custom)


def register_video_file(video_id: int, path: str, label: str, codec: str, height: int | None, size_bytes: int,
                        device: str | None = None, seconds: float | None = None, db_path: str | None = None) -> None:
    """A reused file (without converting again) arrives without device/seconds and keeps the recorded ones."""
    conn = get_db(db_path)
    try:
        conn.execute(
            "INSERT INTO video_files (path, video_id, label, codec, height, size_bytes, device, seconds, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET video_id = excluded.video_id, "
            "label = excluded.label, codec = excluded.codec, height = excluded.height, size_bytes = excluded.size_bytes, "
            "device = COALESCE(excluded.device, video_files.device), seconds = COALESCE(excluded.seconds, video_files.seconds)",
            (path, video_id, label, codec, height, size_bytes, device, seconds, utc_now()))
    finally:
        conn.close()


def list_video_files(video_id: int | None = None, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        where, args = ("WHERE video_id = ?", (video_id,)) if video_id is not None else ("", ())
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM video_files {where} ORDER BY height DESC, codec, path", args).fetchall()]
    finally:
        conn.close()


def video_indexing_started(video_id: int, db_path: str | None = None) -> bool:
    """The index identifies the video by play_path: after the first subtitle/scene, it can no longer change."""
    conn = get_db(db_path)
    try:
        return conn.execute(
            "SELECT 1 FROM job_steps s JOIN jobs j ON j.id = s.job_id WHERE j.video_id = ? AND s.started_at IS NOT NULL "
            "AND (s.step_type LIKE 'subtitle:%' OR s.step_type LIKE 'scenes:%') LIMIT 1", (video_id,)).fetchone() is not None
    finally:
        conn.close()


# ── Creation: elements and projects ──────────────────────────────────────────
# Same access model as recipes: owner, or shared with 'use' / 'edit'.

def _create_dict(row, access: str = "owner") -> dict:
    return {"id": row["id"], "type": row["type"], "kind": row["kind"], "name": row["name"],
            "data": json.loads(row["data"]), "version": row["version"], "access": access,
            "owner_id": row["owner_id"], "updated_at": row["updated_at"]}


def _create_access(conn, item_id: int, user_id: int, item_type: str):
    row = conn.execute("SELECT * FROM create_items WHERE id = ? AND type = ?", (item_id, item_type)).fetchone()
    if not row:
        return None, None
    if row["owner_id"] == user_id:
        return row, "owner"
    sh = conn.execute("SELECT access FROM create_shares WHERE item_id = ? AND user_id = ?",
                      (item_id, user_id)).fetchone()
    return (row, sh["access"]) if sh else (None, None)


def _create_snapshot(conn, item_id: int, version: int, name: str, data: dict, note: str, user_id: int) -> None:
    conn.execute("INSERT INTO create_versions (item_id, version, name, data, note, created_by, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (item_id, version, name, json.dumps(data, ensure_ascii=False), note, user_id, utc_now()))


def add_create_item(owner_id: int, item_type: str, kind: str, name: str, data: dict, note: str = "",
                    db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        now = utc_now()
        cur = conn.execute(
            "INSERT INTO create_items (owner_id, type, kind, name, data, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            (owner_id, item_type, kind, name, json.dumps(data, ensure_ascii=False), now, now))
        _create_snapshot(conn, cur.lastrowid, 1, name, data, note, owner_id)
        return _create_dict(conn.execute("SELECT * FROM create_items WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def get_create_item(item_id: int, user_id: int, item_type: str, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row, access = _create_access(conn, item_id, user_id, item_type)
        return _create_dict(row, access) if row else None
    finally:
        conn.close()


def list_create_items(user_id: int, item_type: str, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT i.*, s.access AS _access, u.name AS owner_name FROM create_items i "
            "LEFT JOIN create_shares s ON s.item_id = i.id AND s.user_id = ? "
            "LEFT JOIN users u ON u.id = i.owner_id "
            "WHERE i.type = ? AND (i.owner_id = ? OR s.user_id IS NOT NULL) ORDER BY i.name COLLATE NOCASE",
            (user_id, item_type, user_id)).fetchall()
        out = []
        for r in rows:
            mine = r["owner_id"] == user_id
            d = _create_dict(r, "owner" if mine else r["_access"])
            if not mine:
                d["owner_name"] = r["owner_name"]
            out.append(d)
        return out
    finally:
        conn.close()


def get_create_item_data(item_id: int, db_path: str | None = None) -> dict:
    conn = get_db(db_path)
    try:
        r = conn.execute("SELECT data FROM create_items WHERE id = ?", (item_id,)).fetchone()
        return json.loads(r["data"]) if r else {}
    finally:
        conn.close()


def get_create_elements_by_ids(ids: list[int], db_path: str | None = None) -> list[dict]:
    """Elements already attached to a project (access was checked when attaching). Keeps the requested order."""
    if not ids:
        return []
    conn = get_db(db_path)
    try:
        marks = ",".join("?" * len(ids))
        rows = conn.execute(f"SELECT * FROM create_items WHERE type = 'element' AND id IN ({marks})", ids).fetchall()
        found = {r["id"]: _create_dict(r, "use") for r in rows}
        return [found[i] for i in ids if i in found]
    finally:
        conn.close()


def update_create_item(item_id: int, user_id: int, item_type: str, name: str | None = None,
                       data: dict | None = None, note: str = "", db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row, access = _create_access(conn, item_id, user_id, item_type)
            if not row or access not in ("owner", "edit"):
                conn.execute("ROLLBACK")
                return None
            new_name = name if name is not None else row["name"]
            new_data = data if data is not None else json.loads(row["data"])
            if (new_name, new_data) != (row["name"], json.loads(row["data"])):
                version = row["version"] + 1
                conn.execute("UPDATE create_items SET name = ?, data = ?, version = ?, updated_at = ? WHERE id = ?",
                             (new_name, json.dumps(new_data, ensure_ascii=False), version, utc_now(), item_id))
                _create_snapshot(conn, item_id, version, new_name, new_data, note, user_id)
            out = _create_dict(conn.execute("SELECT * FROM create_items WHERE id = ?", (item_id,)).fetchone(), access)
            conn.execute("COMMIT")
            return out
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def delete_create_item(item_id: int, owner_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM create_items WHERE id = ? AND owner_id = ?",
                            (item_id, owner_id)).rowcount > 0
    finally:
        conn.close()


def projects_using_element(element_id: int, db_path: str | None = None) -> int:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT data FROM create_items WHERE type = 'project'").fetchall()
        return sum(element_id in json.loads(r["data"]).get("element_ids", []) for r in rows)
    finally:
        conn.close()


def element_usage(element_id: int, user_id: int, db_path: str | None = None) -> dict:
    """Who uses the element: the projects the person can see, by name; the others, only the count."""
    conn = get_db(db_path)
    try:
        seen, hidden = [], 0
        rows = conn.execute("SELECT id, name, kind, data FROM create_items WHERE type = 'project' "
                            "ORDER BY updated_at DESC, id DESC").fetchall()
        for r in rows:
            if element_id not in json.loads(r["data"]).get("element_ids", []):
                continue
            if _create_access(conn, r["id"], user_id, "project")[0]:
                seen.append({"id": r["id"], "name": r["name"], "kind": r["kind"]})
            else:
                hidden += 1
        return {"projects": seen, "hidden": hidden}
    finally:
        conn.close()


def list_create_versions(item_id: int, user_id: int, item_type: str, db_path: str | None = None) -> list[dict] | None:
    conn = get_db(db_path)
    try:
        row, _ = _create_access(conn, item_id, user_id, item_type)
        if not row:
            return None
        rows = conn.execute(
            "SELECT v.version, v.name, v.note, v.created_at, u.name AS author FROM create_versions v "
            "LEFT JOIN users u ON u.id = v.created_by WHERE v.item_id = ? ORDER BY v.version DESC",
            (item_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_create_version(item_id: int, version: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        r = conn.execute("SELECT name, data FROM create_versions WHERE item_id = ? AND version = ?",
                         (item_id, version)).fetchone()
        return {"name": r["name"], "data": json.loads(r["data"])} if r else None
    finally:
        conn.close()


def get_create_shares(item_id: int, user_id: int, item_type: str, db_path: str | None = None) -> list[dict] | None:
    """Only the owner sees who it was shared with."""
    conn = get_db(db_path)
    try:
        _, access = _create_access(conn, item_id, user_id, item_type)
        if access != "owner":
            return None
        rows = conn.execute("SELECT s.user_id, s.access, u.name, u.email FROM create_shares s "
                            "JOIN users u ON u.id = s.user_id WHERE s.item_id = ? ORDER BY u.name", (item_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def set_create_shares(item_id: int, user_id: int, item_type: str, shares: list[dict],
                      db_path: str | None = None) -> list[dict] | None:
    conn = get_db(db_path)
    try:
        _, access = _create_access(conn, item_id, user_id, item_type)
        if access != "owner":
            return None
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM create_shares WHERE item_id = ?", (item_id,))
            for sh in shares:
                uid, level = sh.get("user_id"), sh.get("access")
                if not isinstance(uid, int) or uid == user_id or level not in ("use", "edit"):
                    continue
                if conn.execute("SELECT 1 FROM users WHERE id = ? AND active = 1", (uid,)).fetchone():
                    conn.execute("INSERT OR REPLACE INTO create_shares (item_id, user_id, access, created_at) "
                                 "VALUES (?, ?, ?, ?)", (item_id, uid, level, utc_now()))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return get_create_shares(item_id, user_id, item_type, db_path)


# ── Creation: images ─────────────────────────────────────────────────────────

def _image_dict(row) -> dict:
    d = dict(row)
    d["refs"] = json.loads(d["refs"])
    d["approved"] = bool(d["approved"])
    return d


def add_create_image(item_id: int, user_id: int, target: str, db_path: str | None = None, **fields) -> dict:
    values = {"item_id": item_id, "user_id": user_id, "target": target, "created_at": utc_now(), **fields}
    if "refs" in values:
        values["refs"] = json.dumps(values["refs"])
    conn = get_db(db_path)
    try:
        # column names come only from the code, never from the API caller
        cur = conn.execute(f"INSERT INTO create_images ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                           list(values.values()))
        return _image_dict(conn.execute("SELECT * FROM create_images WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def get_create_image(image_id: int, db_path: str | None = None) -> dict | None:
    """No access check: the caller checks access to the item (`item_type`)."""
    conn = get_db(db_path)
    try:
        r = conn.execute("SELECT g.*, i.type AS item_type FROM create_images g JOIN create_items i ON i.id = g.item_id "
                         "WHERE g.id = ?", (image_id,)).fetchone()
        return _image_dict(r) if r else None
    finally:
        conn.close()


def list_create_images(item_id: int, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM create_images WHERE item_id = ? ORDER BY id DESC", (item_id,)).fetchall()
        return [_image_dict(r) for r in rows]
    finally:
        conn.close()


def approved_reference(element_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        r = conn.execute("SELECT * FROM create_images WHERE item_id = ? AND target = 'candidate' AND approved = 1 "
                         "AND status = 'done'", (element_id,)).fetchone()
        return _image_dict(r) if r else None
    finally:
        conn.close()


def approve_create_image(image_id: int, approved: bool, db_path: str | None = None) -> None:
    """One approved per target: the element reference, each sheet view, each scene."""
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            r = conn.execute("SELECT * FROM create_images WHERE id = ?", (image_id,)).fetchone()
            if r and approved and r["target"] != "image":   # in an image project several favorites can be marked
                conn.execute("UPDATE create_images SET approved = 0 WHERE item_id = ? AND target = ? "
                             "AND scene_id = ? AND view = ?", (r["item_id"], r["target"], r["scene_id"], r["view"]))
            conn.execute("UPDATE create_images SET approved = ? WHERE id = ?", (int(approved), image_id))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def delete_create_image(image_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return conn.execute("DELETE FROM create_images WHERE id = ? AND status != 'running'",
                            (image_id,)).rowcount > 0
    finally:
        conn.close()


def count_pending_images(user_id: int, db_path: str | None = None) -> int:
    conn = get_db(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM create_images WHERE user_id = ? AND status IN ('queued','running')",
                            (user_id,)).fetchone()[0]
    finally:
        conn.close()


def claim_create_image(db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        r = conn.execute("SELECT * FROM create_images WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
        if r:
            conn.execute("UPDATE create_images SET status = 'running', started_at = ?, finished_at = NULL "
                         "WHERE id = ?", (utc_now(), r["id"]))
        conn.execute("COMMIT")
        return _image_dict(r) if r else None
    finally:
        conn.close()


def finish_create_image(image_id: int, file: str = "", error: str = "", seconds: float | None = None,
                        prompt: str | None = None, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        # `prompt`: the text actually sent to the model (translated), to repeat the result
        conn.execute("UPDATE create_images SET status = ?, file = ?, error = ?, seconds = ?, "
                     "prompt = COALESCE(?, prompt), finished_at = ? WHERE id = ?",
                     ("failed" if error else "done", file, error[:500], seconds, prompt, utc_now(), image_id))
    finally:
        conn.close()


def set_create_image_size(image_id: int, width: int, height: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE create_images SET width = ?, height = ? WHERE id = ?", (width, height, image_id))
    finally:
        conn.close()


def add_create_image_tokens(image_id: int, prompt: int, completion: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE create_images SET prompt_tokens = COALESCE(prompt_tokens, 0) + ?, "
                     "completion_tokens = COALESCE(completion_tokens, 0) + ? WHERE id = ?",
                     (prompt, completion, image_id))
    finally:
        conn.close()


def add_step_tokens(step_id: int, prompt: int, completion: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE job_steps SET prompt_tokens = COALESCE(prompt_tokens, 0) + ?, "
                     "completion_tokens = COALESCE(completion_tokens, 0) + ? WHERE id = ?",
                     (prompt, completion, step_id))
    finally:
        conn.close()


def list_create_activity(user_id: int, limit: int = 30, db_path: str | None = None) -> list[dict]:
    """Create area generations for the queue: of the person's items and those shared with them
    (file uploads are not a process)."""
    conn = get_db(db_path)
    try:
        rows = conn.execute(
            "SELECT g.*, i.name AS item_name, i.type AS item_type FROM create_images g "
            "JOIN create_items i ON i.id = g.item_id "
            "WHERE g.engine != 'upload' AND (i.owner_id = ? OR EXISTS "
            "(SELECT 1 FROM create_shares s WHERE s.item_id = i.id AND s.user_id = ?)) "
            "ORDER BY CASE g.status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, g.id DESC LIMIT ?",
            (user_id, user_id, max(1, min(limit, 200)))).fetchall()
        return [_image_dict(r) for r in rows]
    finally:
        conn.close()


def requeue_running_images(db_path: str | None = None) -> int:
    conn = get_db(db_path)
    try:
        return conn.execute("UPDATE create_images SET status = 'queued' WHERE status = 'running'").rowcount
    finally:
        conn.close()


# ── Converter ────────────────────────────────────────────────────────────────

def _conversion_dict(row) -> dict:
    d = dict(row)
    d["spec"], d["tracks"] = json.loads(d.pop("spec_json")), json.loads(d.pop("tracks_json"))
    d["info"] = json.loads(d.pop("info_json", None) or "null")
    return d


_CONVERSIONS = (
    "SELECT c.*, v.name AS video_name, v.play_path, j.status AS job_status, s.status AS step_status, "
    "s.progress_pct, s.error_message, s.started_at, s.finished_at FROM conversions c "
    "JOIN videos v ON v.id = c.video_id LEFT JOIN jobs j ON j.id = c.job_id "
    "LEFT JOIN job_steps s ON s.job_id = c.job_id AND s.step_type = 'conv:' || c.id "
)


def create_conversion(video_id: int, user_id: int, name: str, preset: str | None, spec: dict, tracks: list,
                      playable: bool, estimate_bytes: int, batch: str = "", db_path: str | None = None) -> int:
    conn = get_db(db_path)
    try:
        return conn.execute(
            "INSERT INTO conversions (video_id, user_id, name, preset, spec_json, tracks_json, playable, estimate_bytes, "
            "created_at, batch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (video_id, user_id, name, preset, json.dumps(spec), json.dumps(tracks), int(playable), estimate_bytes,
             utc_now(), batch)).lastrowid
    finally:
        conn.close()


def set_conversion_job(ids: list[int], job_id: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.executemany("UPDATE conversions SET job_id = ? WHERE id = ?", [(job_id, i) for i in ids])
    finally:
        conn.close()


def set_conversion_output(cid: int, path: str, size: int, device: str, db_path: str | None = None,
                          info: dict | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("UPDATE conversions SET output_path = ?, size_bytes = ?, device = ?, info_json = ? WHERE id = ?",
                     (path, size, device, json.dumps(info) if info else None, cid))
    finally:
        conn.close()


def get_conversion(cid: int, db_path: str | None = None) -> dict | None:
    conn = get_db(db_path)
    try:
        row = conn.execute(_CONVERSIONS + "WHERE c.id = ?", (cid,)).fetchone()
        return _conversion_dict(row) if row else None
    finally:
        conn.close()


def list_conversions(video_id: int | None = None, user_id: int | None = None, limit: int = 100, batch: str = "",
                     db_path: str | None = None) -> list[dict]:
    """Of the item (everyone's, the archive is shared) or of the person."""
    where, arg = ("c.video_id = ?", video_id) if video_id is not None else ("c.user_id = ?", user_id)
    args = [arg]
    if batch:
        where, args = where + " AND c.batch = ?", args + [batch]
    conn = get_db(db_path)
    try:
        rows = conn.execute(f"{_CONVERSIONS}WHERE {where} ORDER BY c.id DESC LIMIT ?", (*args, limit)).fetchall()
        return [_conversion_dict(r) for r in rows]
    finally:
        conn.close()


def list_audio_conversions(video_id: int | None = None, db_path: str | None = None) -> list[dict]:
    where, args = "json_extract(c.spec_json, '$.kind') = 'audio' AND c.output_path IS NOT NULL", []
    if video_id is not None:
        where, args = where + " AND c.video_id = ?", [video_id]
    conn = get_db(db_path)
    try:
        sql = _CONVERSIONS.replace("v.play_path, ", "v.play_path, v.raw_path, ")
        return [_conversion_dict(r) for r in conn.execute(f"{sql}WHERE {where} ORDER BY c.id DESC", args)]
    finally:
        conn.close()


def delete_conversion(cid: int, db_path: str | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("DELETE FROM conversions WHERE id = ?", (cid,))
    finally:
        conn.close()


def _convert_profile(row) -> dict:
    return {"id": row["id"], "name": row["name"], "spec": json.loads(row["spec_json"])}


def list_convert_profiles(owner_id: int, db_path: str | None = None) -> list[dict]:
    conn = get_db(db_path)
    try:
        return [_convert_profile(r) for r in conn.execute(
            "SELECT * FROM convert_profiles WHERE owner_id = ? ORDER BY name COLLATE NOCASE, id", (owner_id,))]
    finally:
        conn.close()


def save_convert_profile(owner_id: int, name: str, spec: dict, profile_id: int | None = None,
                         db_path: str | None = None) -> dict | None:
    """Creates, or changes the person's own. None = someone else's profile or does not exist."""
    now = utc_now()
    conn = get_db(db_path)
    try:
        if profile_id is None:
            profile_id = conn.execute(
                "INSERT INTO convert_profiles (owner_id, name, spec_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (owner_id, name, json.dumps(spec), now, now)).lastrowid
        elif not conn.execute("UPDATE convert_profiles SET name = ?, spec_json = ?, updated_at = ? "
                              "WHERE id = ? AND owner_id = ?", (name, json.dumps(spec), now, profile_id, owner_id)).rowcount:
            return None
        return _convert_profile(conn.execute("SELECT * FROM convert_profiles WHERE id = ?", (profile_id,)).fetchone())
    finally:
        conn.close()


def delete_convert_profile(profile_id: int, owner_id: int, db_path: str | None = None) -> bool:
    conn = get_db(db_path)
    try:
        return bool(conn.execute("DELETE FROM convert_profiles WHERE id = ? AND owner_id = ?",
                                 (profile_id, owner_id)).rowcount)
    finally:
        conn.close()
