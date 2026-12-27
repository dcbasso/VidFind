# Semantic / hybrid search

The **Search all** tab (shortcut `1`) searches speech **and** scenes in a single ranking,
combining keyword (BM25) with semantic similarity (embeddings).
It finds "talked about money" even when what was said was "cash" or "budget".

## How it works

- The embedding model is served by **Ollama** (`OLLAMA_EMBED_MODEL`).
- **Meilisearch** calls Ollama by itself: when indexing documents and on every search
  (to vectorize the query). The indexer only configures the `default` embedder on the
  `videos` (field `context`) and `video_scenes` (`description`) indexes.
- **Context window**: short subtitle segments ("clients.") produce generic vectors
  that pollute the top results. Each subtitle has a `context` field = the segment
  itself + neighbors up to `EMBED_CONTEXT_MIN_CHARS` (default 200, at most 2 on each
  side). It only feeds the embedding: display, highlighting and keyword search
  still use `text`.
- `/api/search/all` uses *federated multi-search*; `/api/search` and
  `/api/search/scenes` also accept `mode`.

| `mode`     | `semanticRatio` | Use                                  |
|------------|-----------------|--------------------------------------|
| `hybrid`   | 0.5             | default                              |
| `semantic` | 1.0             | meaning only                         |
| `keyword`  | —               | exact terms only (previous behavior) |

Queries with fewer than 4 characters (the user is still typing) use keyword/prefix
only: the vector part always returns "the least distant" items and, with no meaning
in the query, that is noise. The response carries `"mode_reason": "short_query"`.

If the embedder is not ready yet (or Ollama is down), the API automatically falls back
to `keyword` and returns `"mode": "keyword"` with
`"mode_reason": "embedder_unavailable"`; only in that case the UI shows a warning.

## Already processed videos

**They do not need to be reprocessed.** When it receives the embedder configuration,
Meilisearch vectorizes all existing documents in the background. Follow it at
`GET /tasks?types=settingsUpdate` on Meilisearch. Meanwhile search keeps working
(results not yet vectorized show up through keywords only).

## Automatic index maintenance

At startup, the indexer runs a one-time maintenance (versioned in
`settings.index_maintenance_version` in SQLite) that fills the `context` of existing
subtitles and removes scenes saved with a vision model refusal
("I'm sorry, I cannot assist…"). New refusals are detected on the spot: the frame is
sent once more with an explicit instruction and, if the refusal persists, the scene is
skipped; in translation, the refusal is discarded and the original text is kept.

## Index writes and unavailable Ollama

With the embedder configured, **every document write depends on Ollama**: if it is
down, Meilisearch cannot generate the vector and the whole task fails (the documents do
not get into keyword search either). That is why the indexer writes everything through
`index_documents()`, which sends, **waits for the task** and checks the status:

- failure → new attempt with backoff (`INDEX_WRITE_RETRIES`, default 3);
- embedding failure with Ollama unreachable → immediate error (Meilisearch already
  retried for ~9 min before failing the task; insisting only blocks the queue);
- persistent error → the step ends as `failed` and the job goes to the queue with
  **"retry"**. IDs are deterministic, so rewriting is idempotent.

Scenes are written in batches of `SCENES_FLUSH_EVERY` frames (default 10); the
checkpoint only advances after the batch is written, so a retry redoes at most one
batch. An Ollama HTTP error while describing a frame also fails the step (before, the
scene was silently skipped). Index maintenance only sets `index_maintenance_version`
after all tasks finish successfully.

## Upgrading from Meilisearch v1.7

Hybrid search requires Meilisearch ≥ v1.13 (the compose file uses v1.15). A v1.7
database does not open in the new version, so you must migrate through a dump **once**,
with the old container still running:

```bash
git pull                       # brings the compose file with v1.15
./scripts/migrate-meili.sh     # dump on v1.7 → import on v1.15
```

The old database is kept as `data.ms.v1.7-bak` inside the `meili_data` volume.
New installations do not need this.

## Settings

| Variable             | Default                   | Notes |
|----------------------|---------------------------|-------|
| `OLLAMA_EMBED_MODEL` | `paraphrase-multilingual` | empty disables it. Validated with real data (all presets) |
| `EMBED_CONTEXT_MIN_CHARS` | `200`             | minimum size of the vectorized text per subtitle (segment + neighbors) |
| `SEMANTIC_MIN_SCORE` | `0.72`                    | relevance cut-off (0–1); raise it if there is noise, lower it if results are missing |
| `INDEX_WRITE_RETRIES` | `3`                      | attempts per Meilisearch write before failing the step |
| `INDEX_RETRY_BACKOFF` | `5`                      | initial wait in seconds between attempts (doubles each time) |
| `INDEX_TASK_TIMEOUT` | `900`                     | seconds to wait for each Meilisearch task |
| `SCENES_FLUSH_EVERY` | `10`                      | scene frames per written batch (aligned with the checkpoint) |

Changing the model makes Meilisearch **re-vectorize** the whole archive (dimensions change).

**Each model has its own score scale**: when you change it, recalibrate `SEMANTIC_MIN_SCORE`.
Test on 2026-12-23 (RTX 3060, 1 video, 61 documents): `bge-m3` did not beat
`paraphrase-multilingual` and separated relevant from noise worse (hits ~0.73,
noise ~0.69: no cut-off works). With 0.6 it returns almost the whole archive.
Retest on 2026-12-23 with 18 videos (554 speech lines, 374 scenes), relevant × distractor queries
(football, cake, tire, airplane), semantic only:

| embedder | relevant (speech / scenes) | distractors (speech / scenes) |
|---|---|---|
| `paraphrase-multilingual` | 0.75–0.86 / 0.85–0.92 | up to 0.71 / up to 0.62 |
| `bge-m3` | 0.74–0.79 / 0.85–0.89 | up to 0.73 / up to 0.76 |

`bge-m3` ranks the top speech results slightly better, but no cut-off separates relevant from noise;
`paraphrase-multilingual` stays. With it, 0.65 still lets noise through in speech and **0.72** removes
all distractors without losing relevant results (the value adopted in that test).
Caveat: the whole test archive is interviews at the same location.

Calibration of `paraphrase-multilingual` (same test, number of results in Search all; queries in Portuguese,
as in the archive):

| query | 0.60 | 0.65 | 0.70 |
|---|---|---|---|
| "quanto custa" (how much does it cost; not in the archive) | 5 | **0** | 0 |
| "Solu" (still typing) | 17 | **0** | 0 |
| "construção de casas" (house building) | 21 | **4** | 0 |
| "atendimento ao consumidor" (customer service) | 31 | **16** | 8 |

0.65 removes the noise and keeps the hits; 0.70 already loses valid queries. _(Older test, with 1 video; superseded by the retest above, which adopted 0.72.)_

## Performance (CPU / J1800)

- `paraphrase-multilingual` (~280M parameters) is light enough for CPU.
- With `OLLAMA_MAX_LOADED_MODELS=1`, the embedding model competes for memory with the
  scene/translation model: during indexing Ollama swaps models often. It works, just
  slower. With spare RAM, use `2`.
- **Assistant (Ask):** each question vectorizes the search (embeddings) and then calls the chat
  model. With `OLLAMA_MAX_LOADED_MODELS=1` they evict each other from memory and the first token
  takes ~6 s every time; with `2` (and a larger `OLLAMA_KEEP_ALIVE`) it drops to tens of ms. See the
  Admin > AI metrics panel.
  After restarting Ollama, the first question pays for the cold load (~70 s on the test VM).
- The first vectorization of a large archive can take hours: run it overnight.
