# VidFind — Project Context

## Language

**English is the language of this project.** Commit messages, PR titles, descriptions and review comments, documentation, code comments, docstrings, identifiers and log messages are written in English. The codebase is being migrated: when you touch Portuguese text that is not a translation, rewrite it in English.

Portuguese stays where it is actually a translation or Portuguese-specific data: the `pt` entries in `web/static/i18n.js` (never replace them with English), `README_PTBR.md`, the `.todo/*.pt-BR.md` copies, and the Portuguese handling of user input and content (prompts and detection patterns per content language). UI text goes in all three languages (`pt`, `en`, `es`).

`.todo/FEATURES.md` and `.todo/REDESIGN.md` each have a `.pt-BR.md` copy: update both together.

LLM prompts and the data given to the model are in English. The answer language is set by `rag.language_rule(lang, text)`: pass the text the person typed, and repeat the rule after tool results (the small model answers in the language of what it just read).

## What it is

**VidFind** — a system to index and text-search the spoken content of videos in a local archive. It transcribes the videos with Whisper, saves `.srt` subtitles, indexes the segments in Meilisearch and exposes a web search interface that returns timestamps.

## Architecture (Docker Compose services)

```
├── docker-compose.yml          ← base (CPU); docker-compose.gpu.yml is the NVIDIA overlay
├── .env                        ← VIDEOS_PATH, MEILI_MASTER_KEY, models (see presets/)
├── shared/                     ← code used by web and worker (database, AI, rules)
├── web/                        ← Flask: app.py + *_routes.py, templates/, static/
├── indexer/indexer.py          ← persistent worker: the job queue
├── downloader/, upscaler/, imagegen/, tts/, sandbox/   ← optional or isolated services
└── scripts/, docs/, tests/
```

| Service          | Image / Build          | Purpose                                     |
|------------------|------------------------|---------------------------------------------|
| `web`            | ./web                  | Interface and API, port 8080                |
| `indexer`        | ./indexer              | Persistent worker: transcription, scenes, indexing, conversions, edits, creation queue |
| `meilisearch`    | getmeili/meilisearch   | Full-text and semantic search               |
| `whisper-worker` | openai-whisper-asr-webservice | Audio to SRT transcription over HTTP |
| `ollama`         | ollama/ollama          | Local models (chat, vision, translation, embeddings) |
| `downloader`     | ./downloader           | Downloads links with yt-dlp                 |
| `skill-runner`   | ./sandbox              | Runs skill scripts in isolation             |
| `upscaler`, `imagegen`, `tts` | ./upscaler, ./imagegen, ./tts | Optional, enabled by compose profiles |

## Indexing pipeline (`indexer/indexer.py`)

1. The worker claims a job from the queue in SQLite (created by upload, download, import or reprocessing)
2. Each job has steps with checkpoints: conversions, subtitles, translations, scenes, indexing
3. Subtitles: `ffmpeg` extracts WAV PCM 16kHz mono, Whisper returns the SRT in the video's primary language; it is saved in the `srt_data` volume, mirroring the folder structure
4. Speech is indexed in `videos` with `id`, `video_path`, `video_name`, `folder`, `srt_path`, `start`, `end`, `timestamp`, `text` (main search field) and `context` (segment + neighbors; only feeds the semantic search embedding)
5. Scenes: frames are described by the vision model and indexed in `video_scenes`

## Web API (`web/app.py`)

- `GET /` — serves `index.html`
- `GET /video` — serves `video.html` (video and audio detail page): player with subtitles, timeline (speech/scenes/cuts, keyboard), Transcript/Scenes/Details/Files/Cuts panel (**Files**: versions to watch or download, SRT/TXT/scenes and audio track export; the Download button opens the tab) and **Manage** (only what changes the item: collection, swap audio track, thumbnail, tags, delete); styles in `web/static/video.css`
- **Converter** (Convert menu, `/convert`; `shared/convert.py`, `web/convert_routes.py`, `web/static/convert.js`): `GET /api/convert/source?video_path=`, `POST /api/convert/check`, `POST /api/convert {video_path, items:[{preset}|{spec, tracks?, name?}]}` (one job with a `conv:<id>` step per output, in order; does not count as video state), `GET /api/convert[?video_path=|batch=]`, `POST /api/convert/plan {video_paths, items}` (batch: what it generates and what it skips; web sends one `POST /api/convert` per file with the same `batch`, column `conversions.batch`), `GET /api/convert/<id>/file[?download=1]`, `DELETE /api/convert/<id>`, `/api/convert/profiles` (personal). Tables `conversions` and `convert_profiles`; files in `VIDEOS_PATH/.converted/<video_id>/`; they do not go into `video_files` nor change the player. `spec.kind` = `video`|`audio`|`image` (no `kind` = video): audio comes from an audio item or from a video's track (same queue; `shared/audio_edit.command`); images are converted on the spot by `web` (`shared/images.convert`, no job), which rebuilds the image from its pixels so that no metadata gets through unless asked for. Subtitles (`spec.subs` = `embed`|`burn`): VidFind transcripts (`convert.transcripts`) or tracks from the original; burned-in ones use libass `force_style`, where top-center is 6. `GET /api/convert/extracted` groups the audio taken from videos (the video's Audios tab, `web/static/extracted.js`). **Items taken from videos** (`shared/derived.py`, table `derived_items`): each extracted track/excerpt becomes an audio item in the archive (the worker creates it with `derived.sync`, with no job or transcription, with its own file in `RAW/`); the other formats remain conversions of the video (`derived.conversions_of`) and are deleted together with the item. `GET /api/audio/item` and `web/static/audio_page.js` build the audio page (same `video.html`); `/api/transcript` returns the source video's speech (`from_source`). **Web copy** (`shared/webcopy.py`, table `web_copies`): the worker creates on its own an H.264 MP4 for what the browser cannot open (conversion with `preset=webcopy`, low priority; `POST /api/video/web-copy` asks again); `web/static/watch.js` chooses what plays. Video, audio and image use the same screen model (`video.css`: viewer on the left, tabs on the right, Manage in a dialog). **Frames**: `POST /api/video/frame {video_path, time, format: png|jpg}` saves the frame as an image in the archive (`shared/frames.py`), `GET /api/video/frames?video_path=` (Frames tab, `web/static/frames.js`). **Frame rate**: `tech.frame_timing` measures from the packets (`video_tech.fps_mode` cfr|vfr); "same as original" writes CFR if the source is CFR. Pending items in `.todo/FEATURES.md` 11.6
- `GET /api/home` — **Home** screen (`/`, `web/static/home.js`): to review, open comments, recently added. Search sits in the top bar on every screen (`shell.js`, `#vf-q`); results come grouped by video and "Where to search" replaces the old Subtitles/Scenes tabs (`?tab=legendas|cenas` still work)
- `GET /api/config` — injectable configuration (`web/config.json`)
- **Audio** (`shared/media.py`: `AUDIO_EXTS`, `is_audio`, `free_name`): same catalog as videos (`videos`), told apart by extension; `create_job` forces no scenes/conversion; cuts and frames return `audio_not_supported`; `/api/library?kind=audio|video`; the All, Videos, Audio and Images menus (`?tab=todos|videos|audios|imagens`) use the same screen with a fixed type (`SECTIONS` in `library.js`). The name without extension is the subtitle key, so an audio file never repeats the name of a video in the folder
- **Images** (`shared/images.py`, `shared/media.py: IMAGE_EXTS`): JPG/PNG/WebP/GIF (no SVG), same catalog, no worker steps; upload checks the content with Pillow and writes the technical data in `web` itself; `/video?path=` redirects to `/image` (`web/image_routes.py`, `web/static/image.js`), camera data via `GET /api/image/info`. Only `web` imports Pillow (conversion included)
- **Batch upload** (`web/static/add_files.js`): several files, one at a time, through the same chunk API; the job is created as soon as each video/audio is uploaded; `DELETE /api/uploads/<id>` cancels and deletes the partial file (owner or admin). `/upload?kind=video|audio|image` preselects the type (menu buttons)
- **Audio quality** (`shared/audio_quality.py`, table `audio_quality`): the worker measures each track in its own thread (LUFS, LRA, true peak, silences, clipping, dead channel, phase, waveform); `GET /api/audio/quality?video_path=`; `quality` filter in the Library and `audio_quality` in the assistant. Audio routes in `web/audio_routes.py`: `GET /api/audio/export?video_path=&track=&format=&mono=`, `POST /api/audio/save` (a track becomes a new item) and `POST /api/audio/track {audio_path, mode: add|replace}` (new video; picture copied); the original never changes (`shared/audio_edit.py`). `GET /api/audio/info`, `PUT /api/audio/tracks` and `PUT /api/video/rights`: embedded metadata, role/language per track and rights (`shared/audio_meta.py`); `rights` and `role` filters in the Library. Export/save accept `start`, `end`, `fade_in`, `fade_out`, `normalize` (-23|-16|-14). **Who speaks**: `GET/POST /api/audio/speakers`, `PUT .../names` — job with a `speakers` step (does not count as video state), sherpa-onnx on CPU in the indexer (`shared/speakers.py`)
- **Access** (`web/auth.py`): `can_see_queue` (setting `queue_editors`, on by default; when off, the editor only receives their own jobs from `/api/jobs` and does not see the Processing queue menu) and `can_create` (`users.create_access` per person in `PATCH /api/users/<id>`; `null` follows `create_editors`). `/api/auth/me` returns `access: {queue, create}`, used by the menu. `/queue` is the queue screen
- `GET /api/search?q=&folder=&limit=` — Meilisearch search, returns hits with highlighted text (`<mark>`)
- `GET /api/search/scenes?q=&folder=&limit=` — search in the scenes index
- `GET /api/search/all?q=&folder=&limit=&mode=` — **Search all** (speech + scenes, federated multi-search). `mode=hybrid|keyword|semantic` (default `hybrid`) also applies to the two endpoints above; falls back to `keyword` if the embedder is not ready
- `GET /api/ai/models` — AI models enabled for the user's role (chat selector); admin: `/api/ai/providers` (CRUD of providers and models, `discover`, `test`). Providers/models live in SQLite (`ai_providers`, `ai_models`); calls go through LiteLLM (`shared/ai.py`). Today only **local** providers (`ollama`, `openai_compat`); `kind=remote` already exists in the schema, with no keys/encryption yet. Backlog: `.todo/FEATURES.md` section 4
- `POST /api/ask` `{question, model_id?, conversation_id?, folder?, lang?}` (the answer follows the language of the question; `lang`, or the profile preference, settles doubtful cases) — question to the archive (RAG, **SSE** response: events `meta`, `sources`, `token`, `done`, `error`). Hybrid search → numbered excerpts → LLM; non-existent `[n]` citations are removed (`shared/rag.py`). Conversations isolated per user: `GET/DELETE /api/ai/conversations[/<id>]`. With `agent: true` the model uses **read-only** tools (`search_archive`, `list_videos`, `get_transcript` in `shared/agent.py`, up to 5 steps; extra SSE event `tool`); a tool outside the list is refused. The answer is generated in a thread in `web` (`shared/chat_runs.py`, in memory): `GET /api/ai/conversations/<id>/stream` reattaches after changing screens; 409 if the conversation is already answering. `list_videos` uses the technical data and the Library filters; a model without tools falls back to plain search. Old answers are not sent back to the model (only the questions and, when the question says "it/those", the cited videos re-read from the archive) and an answer with no lookup is refused (the server searches): without this it makes things up. Screen: `web/static/assistant.js` (bubble on every page + Ask tab; preference `assistant`)
- `GET /api/ai/metrics` (admin; `?limit=&since=&format=csv`) — measurement of each model call (`shared/ai_metrics.py`, table `ai_metrics`, `vidfind.ai ...` line in `docker logs`): total time, time to first token, tokens and tokens/s (streaming only; agent/scripts have no tok/s). No question/answer text. The SSE `done` event carries `metrics`
- `GET /profile` + `GET/PATCH /api/me/prefs` (`{debug, assistant: bool, theme, lang}`, table `user_prefs`) + `PATCH /api/me/profile` (name; password requires the current one and a browser session) — user profile (`web/profile_routes.py`). With **debug mode** on, the `/api/ask` `done` carries `debug` (search queries, excerpts, agent steps, `num_ctx`) and the screen shows the technical footer
- `GET/PATCH /api/ai/params` (admin) — global model parameters in `settings`: `ai_num_ctx`, `ai_temperature_ask`, `ai_temperature_skill`, `ai_agent_max_steps` (limits in `shared/ai.py: PARAM_SPECS`). Admin > **AI metrics** tab shows averages/medians per model and the latest calls
- `GET /api/skills` (active for the role), `POST /api/skills/<id>/run` `{video_path, instruction?, model_id?}` — runs a content skill over the transcript (SSE, same events). Admin: `/api/skills/all`, `/import` (https url / .zip / text), `PATCH` (review/activate), `/suggest` (lean version), `DELETE`. **Instruction** skills run directly; skills with **scripts** (`.py`/`.sh` from the `.zip`) only run in the isolated `skill-runner` container (no network, no archive/database, uid 65534, limits; `shared/sandbox.py`, `sandbox/runner.py`, `shared/skill_exec.py`, `docs/SKILLS-SANDBOX.md`). Activating requires `confirm_scripts:true` (the admin read the code) and a live runner (`GET /api/sandbox/status`); without a runner, 409/503. Isolation test: `python3 scripts/test-sandbox.py` (on the VM)
- `GET/POST /api/recipes`, `GET/PATCH/DELETE /api/recipes/<id>` (`?format=md` returns Markdown) — **Recipes**: reusable edit requests (goal, rules, start, end, format, structure, examples). Every edit saves a version (`/versions`, `/restore/<v>`); `/duplicate` copies to the user; `PUT /shares` shares with `use` or `edit` (only the owner shares/deletes); `/people` lists who can receive it. Isolated per user: someone else's recipe = 404. Does not execute yet (step 7). `shared/recipes.py`, `web/recipe_routes.py`
- `/create` + `/api/create/*` — **Creative area** (menu; project as a flow Idea → Elements → Scenes → Video → Book, starts with the name, required, and the idea) (phase 1): **elements** (person, animal, vehicle, object, environment, other) and **projects** (plot, elements, scenes) with versions and sharing as in recipes; the AI writes the script in scenes (`/projects/<id>/script`, `/scenes/<sid>/rewrite`). Editors only with the `create_editors` setting (Admin > Global settings, next to the ebook and format permissions). `shared/creation.py`, `web/create_routes.py`, tables `create_items/_versions/_shares`, `docs/CREATION.md`. Video: `.todo/FEATURES.md` section 6
- `/api/create/projects/<id>/book/{outline,chapters/<cid>/write,export/<fmt>}` and `/api/create/ebook` — **ebook** (phase 3): chapters written one at a time (summary of the previous ones in context), illustrations in the same image queue (`scene_id` = `cover` or the chapter id), PDF (reportlab)/EPUB/HTML; the admin enables editors and formats; `POST .../book/audiobook` narrates the chapters (M4B/MP3 with marks) through the queue, `target=audiobook`. `shared/ebook.py`, `web/create_book_routes.py`, `web/static/create_book.js`. In `web` only Python 3.11 syntax is valid
- `/api/create/<group>/<id>/images`, `/api/create/images/<id>/{file,approve}` — **images** (phase 2): queue in `create_images`, generated by the worker loop (`run_next_image`, one GPU task at a time, prompt translated by Ollama) in the optional `imagegen` service (ComfyUI, `imagegen` profile, `IMAGEGEN_URL`, no published port). `shared/imagegen.py` (graphs and engines; only licenses that allow commercial use), `web/create_image_routes.py`, `web/static/create_images.js`, `imagegen/`
- **Image projects** (Creative area > Images): project with `kind=images`, `target=image` in the same queue; aspect ratio/size in `shared/imagegen.py: RATIOS/AREAS`; `POST /api/create/images/<id>/upscale` (`view=upscale`, always from the original; image engines in `shared/upscaling.py: IMAGE_ENGINES`), `.../use` (becomes an element reference); download `?format=png|jpg|webp` with an AI mark in the metadata (PNG/JPG). See `docs/CREATION.md`
- **Elements in image projects and "Used in"**: the image project stores `element_ids`; a new image takes up to 3 approved references (`view=elements`). `GET /api/create/elements/<id>/usage` lists the projects that use the element (those not shared with the person come only as `hidden`)
- `POST /api/create/images/<id>/continue` — **continue a scene**: the last frame of the animation becomes the approved frame of a new scene right after
- `POST /api/create/projects/<id>/video` `{voice?, narration?, subtitles?, transition?, music?}`, `GET/POST/DELETE /api/create/projects/<id>/music` (music uploaded by the person) and `target=clip` in `/images` — **video** (phase 4): animates the approved frame (Wan 2.2 5B in `imagegen`) and assembles the MP4 with ffmpeg in the worker; narration in the optional `tts` service (Kokoro, CPU, `tts` profile, `TTS_URL`). Clips and videos use the same `create_images` queue (`target` `clip`|`video`). `shared/video.py`, `tts/`
- `POST /api/edits/plan` `{recipe_id?, video_id|video_path, instruction?, model_id?}` — the model **proposes** an edit plan (JSON validated against the closed catalog `cut`/`remove_silence`/`vertical`/`burn_subtitles`, `shared/edits.py`); nothing runs. `POST /api/edits/<id>/approve` (**browser session only**, an API key gets 403) creates the `edit:<id>` job in the queue; `GET /api/edits[/<id>]`, `GET /api/edits/<id>/download`, `DELETE`. Isolated per user (someone else's = 404). The worker (`run_edit_step`) only runs an approved plan, does not change the original and writes to `VIDEOS_PATH/.edits/<id>/`
- `POST /api/edits/suggest` `{video_path, instruction, count?, max_seconds?, model_id?}` — **AI cut suggestions**: creates proposals (`status=proposed`, same `batch_id`), with the exact prompt and the original proposal (`proposal_json`); the transcript goes in blocks according to `ai_num_ctx` (max. 6). Nothing is generated until `POST /api/edits/<id>/approve`, which for these candidates accepts `{start, end, vertical?, burn_subtitles?, remove_silence?}`. `shared/cut_suggest.py`
- `GET/PATCH /api/upscaling` — **upscaling**: engines and the state of each on the server (`ready`, `disabled_admin`, `needs_gpu`, `low_vram`, `coming_soon`); the admin sets the default (`auto` = best available) and turns engines off. Upscaling is the `upscale` operation of the edit plan (cuts or the whole video, without `start`/`end`). Engines that run: `lanczos` (in the indexer) and `realesrgan`, `realesrgan_anime`, `realcugan` and, if the image includes them and there is NVIDIA, `rtx_vsr`, `seedvr2` (optional `upscaler` service, compose `upscaling` profile; internal HTTP at `UPSCALER_URL`; without it the state is `not_installed`). `upscaler/upscaler.py`, `shared/upscaling.py`, `web/upscale_routes.py`, `docs/UPSCALING.md`
- `POST /api/edits/manual` `{video_path, start, end, title?, vertical?, burn_subtitles?, remove_silence?}` — **manual cut** (**Cuts** tab in `/video`): born already approved, hence browser session only. Same `ai_edit_plans` table as AI edits (`origin` `manual`|`ai`, `title`, `model_name`, `prompt_json`; `proposal_json`/`batch_id` reserved for cut suggestions). `GET /api/edits?video_path=` lists those of the video; the prompt only comes out in `GET /api/edits/<id>`. `edit:` jobs do not count as the video's processing state. `POST /api/edits/<id>/promote {name?}` saves the finished cut as an **original video**: moves it to `RAW/<collection>`, registers it with `videos.source_video_id` and queues indexing (`ai_edit_plans.promoted_video_id`; deleting the cut does not delete the video). `GET /api/video/lineage?video_path=` returns source and derivatives
- `GET /api/video/delete-preview?video_path=` and `DELETE /api/video?video_path=` — **delete a video** (admin or uploader; browser session only). Deletes exact-name files (original, versions, finished cuts, subtitles), documents from both indexes and the rows in cascade; derived videos remain and only lose `source_video_id`. 409 with a running job; 503 if Meilisearch does not answer (nothing is deleted). `shared/video_delete.py`, `web/delete_routes.py`
- `GET/POST /api/downloads`, `GET/DELETE /api/downloads/<id>`, `POST /<id>/cancel|retry` — **Downloader** (Add > From a link): downloads links (YouTube, Instagram, TikTok…) with yt-dlp into `RAW/<folder>` and creates the indexing job. Isolated per user (someone else's = 404). `GET/PUT/DELETE /api/downloads/cookies` (admin) stores `cookies.txt` and only returns domains. Options: `quality` (RAW), `resolutions`, `extra_langs`, `timebox_interval`; each video carries its latest `job`, and the screen shows a single state up to "Ready to search". Cookies: Admin > Global settings. Rules in `shared/downloads.py`; execution in the `downloader` service (`downloader/downloader.py`, own network with no access to Meilisearch/Ollama, 1 download at a time, self-updating yt-dlp). See `docs/DOWNLOADER.md`
- `GET/POST /api/conversion-profiles`, `PATCH/DELETE /<id>`, `POST /<id>/duplicate` — **Conversion profiles** (H.264/H.265, resolution, quality/CRF, speed, fps, audio; closed lists in `shared/conversion.py`). System (read-only) + personal (someone else's = 404). `profile_ids` in `/api/jobs`, `/api/inbox/import` and `/api/downloads`: each profile = one `convert:<n>` step, with a copy of the settings in `options.conversions`; without the field, `resolutions` applies (legacy, guarantees a web proxy). A conversion failure does not block indexing. Files in `video_files`; `play_path` is the identity in the index and **does not change after the first indexing**. CPU or NVENC: each profile has `spec.device` (`auto`/`cpu`/`gpu`); `settings.conversion_device` is the `auto` policy (`auto` = GPU only for H.265, `nvidia`, `cpu`; 409 when choosing `nvidia` without an OK test in `conversion_gpu`) and `conversion_force_cpu` turns the GPU off. Single rule: `resolve_device` (mirrored in `runsOn`, `conversion.js`). Automatic fallback to CPU. See `docs/CONVERSION.md`
- **Output settings** (`VFConv.dialog`): in cuts, `output` `{codec, quality, crf, speed, fps, audio_kbps, device}` becomes the plan's `output` operation (only a person asks for it); in `profile_ids` a one-off setting `{name, spec}` is also accepted
- `GET/POST /api/collections`, `PATCH/DELETE /<id>` — **Collections** (the name the screen gives to folders; table `collections`, `shared/collections_registry.py`). `folder` is the directory on disk and **does not change**; renaming changes only `name`. Folders already used by videos become collections by themselves. Any user creates; rename/delete = admin or creator; delete only when it has no videos. The `folder` parameter of search, `/api/ask`, upload, download and import still applies (accepts a folder; search also accepts the name). In the interface, never write "folder" for this. Registry: Admin > Collections
- `GET/POST /api/video/comments`, `PATCH/DELETE /<id>`, `PUT /api/video/review` — **comments** at a video instant (one level of replies; resolve; delete = author or admin) and **review status** (`review`/`changes`/`approved`). `shared/review.py`, `web/comment_routes.py`, `web/static/comments.js`; tables `video_comments`, `video_reviews` (cascade when the video is deleted). The Library filters by `review` and the assistant by `review_status`
- `GET/POST /api/fields`, `PATCH/DELETE /<id>` (admin), `GET/PUT /api/video/fields`, `POST /api/video/fields/suggest`, `GET /api/fields/search` — **custom fields** per collection (`text`/`number`/`date`/`choice`/`boolean`); the AI only suggests, a person saves. They enter the Library (`q` and filter `field=<id>:<value>`), Search and the assistant. `shared/fields.py`, `web/field_routes.py`, `web/static/fields.js`
- `GET /api/tags`, `GET/POST/DELETE /api/video/tags` — shared **tags**: any user creates and tags/untags; only the admin deletes a tag (`DELETE /api/tags/<id>`, Admin > Tags). `/api/videos` carries `tags`; the Videos tab filters by them. `shared/tags.py`, `web/tag_routes.py`. The **default** collection (folder `''`, initial name `RAW`) can be renamed by the admin and is never deleted
- `POST /api/videos/move` `{video_paths, collection_id}` — changes the collection in the catalog and in search; **files do not move**; 409 with a running job (`shared/video_move.py`)
- `GET/POST/DELETE /api/video/thumbnail` — automatic thumbnail (generated on first request) or a custom one (uploaded image or `time` from the player); files next to the database (`shared/thumbs.py`)
- `POST /api/create/{elements|projects}/<id>/images/from-video` — Creative area with the archive: `{video_path, time, target}` takes a frame (on the spot); `{video_path, start, end, target:"clip", scene_id}` cuts an excerpt (queue, `engine=archive`, original sound kept in the assembly). The source is stored in `create_images.source_*` and inherited by whatever is generated from it. `/api/jobs` also carries `creations` (the person's generations or those shared with them). **Every process shows start, end, total and tokens** (`VFJobs.timing`); a new process must record `started_at`/`finished_at` and, if it calls a model, the tokens
- `GET /api/folders` — `folder` values present in the archive (the screen filter groups them by collection)
- `GET /api/video/tech?video_path=` — saved **technical data** (container, video, **all** audio tracks, embedded subtitles; `status` `ok`|`pending`|`error`). The indexer fills it in its own thread (`shared/tech.py`, tables `video_tech`, `video_audio_tracks`), for new videos, changed files and the old archive; `/api/jobs` carries `tech: {total, done, errors}`
- `GET /api/languages` — content languages of the archive (`lang` facet of subtitles + scenes) for the language filter
- `GET /api/stats` — Meilisearch index statistics
- `GET /api/system` — aggregated data for the "System data" dialog (folders, videos, subtitles, scenes, last indexing, disk space)
- `GET /api/videos` — lists unique indexed videos with segment counts
- `GET /api/library` — **Library**: `/api/videos` + technical data, with filters (`folder`, `tag`, `resolution`, `audio` = 0|1|2+, `vcodec`, `acodec`, `alang`, `slang`, `lang`, `status`, `q`), `sort`, `page`, `per_page`; returns `facets` (count per option) and `without_tech`. The rule lives in `shared/library.py` (the assistant must use the same one); screen in `web/static/library.js`. Languages and segment counts come from paginated `/documents/fetch` (search would stop at 1000)
- `GET /api/transcript?video_path=` — all segments of a video
- `GET /api/scenes?video_path=` — all scenes of a video
- `GET /api/subtitle?video_path=` — SRT download; `&format=vtt` returns the WebVTT track used by the player
- `GET /api/transcript/txt?video_path=` — TXT download without timestamps
- `GET /api/scenes/txt?video_path=` — scene descriptions download as TXT
- `GET /api/video?path=` — video streaming with byte-range support
- `GET /api/video?path=&download=1` — video download
- `GET /api/resolutions?video_path=` — resolution variants (4k/1080p/720p) that exist on disk for that video (mirrored folder + suffix); feeds the download-by-resolution menu

## Frontend

See **[FRONTEND.md](FRONTEND.md)** for the full SDD (themes, components, APIs, extension rules).

Operational summary:
- Vanilla JS/CSS, no framework/build (rebuild in this style — do not introduce React/Vue/build tooling)
- Injectable configuration in `web/config.json` (logo, title, default theme and language) — do not change code to customize
- Eight themes: `grafite` (default) / `lago` / `ameixa` / `claro` / `estudio` / `contraste` / `sepia` / `papel`, plus `auto` (claro or grafite, following the system) — `data-theme` on `<html>`, 5 roles per theme + formula ramps (`color-mix`), tokens only in `web/static/theme.css`
- i18n **of the interface only** (not the content): `web/static/i18n.js` (pt/en/es) on **every** page (new text goes into all three languages), language selector in the UI, persisted in `localStorage["vf-lang"]`
- Navigation: `web/static/shell.js` creates the side menu and top bar on every screen (a new screen does not draw its own header); accessibility target WCAG 2.1 AA
- Frontend routes: see the Pages table in FRONTEND.md
- Never hardcode colors (use CSS variables) nor UI strings (use `t()`/`data-i18n`)

## Templates

One file per screen in `web/templates/`: `index` (home, search, library, assistant, recipes), `video`, `image`, `create`, `convert`, `upload`, `admin` (also the queue), `profile`, `login`. Details in [FRONTEND.md](FRONTEND.md).

## Essential configuration (`.env`)

```env
VIDEOS_PATH=/path/to/your/videos
MEILI_MASTER_KEY=your-secret-key-here
```

## Main commands

```bash
docker compose up -d                 # start the services (profiles come from COMPOSE_PROFILES)
docker compose logs -f indexer       # follow the worker
docker compose up -d --build web indexer   # apply code changes
python -m pytest -q                  # tests (no Meilisearch or model needed)
```

## Installation and user guidance

Every new feature ships with: an explanation on the screen itself (including how to turn on what appears disabled), a simple deploy, and an updated guide (`docs/INSTALL.md`) and install script (`scripts/install.sh`).

## Hardware profiles (CPU × GPU)

- `docker-compose.yml` is the base (CPU); `docker-compose.gpu.yml` is the NVIDIA overlay (reserves the GPU for `whisper-worker` and `ollama`, `latest-gpu` image, `ASR_QUANTIZATION`).
- Per-profile models live in `presets/*.env` (`cpu`, `nvidia-8gb`, `-12gb`, `-16gb`, `-24gb`), appended to `.env`; the NVIDIA preset sets `COMPOSE_FILE` to enable the overlay. Values appended later override earlier ones.
- Do not create one compose file per VRAM size: what varies is only the choice of models (env). Full guide in `docs/GPU.md`.
- Validated: `nvidia-12gb` on an RTX 3060 12GB (Whisper `medium` float16 ≈ 2.1 GB). The other presets are estimates.

## Whisper model in use

`small` (ASR_ENGINE: faster_whisper) — ~1 GB RAM, great quality. Target hardware: J1800 without a GPU (slow — consider running overnight for large archives).

## Important technical details

- **Idempotency**: the indexer checks that the `.srt` exists in the volume AND is present in the index before reprocessing — safe to run several times.
- **Server messages**: text that Python shows to people (job errors, validation details, version notes) goes into `shared/messages.py` in English, with an `srv.<code>` entry in `i18n.js` in all three languages; screens display it through `VFI18N.serverText()`. Error codes returned by the API are translated as before.
- **Default language**: interface and new installations are English (`web/config.json` `lang`, setting `default_language`); installations created earlier keep the stored `pt-BR`. Transcription uses the video's primary language, chosen at upload.
- **Supported formats**: video containers in `VIDEO_EXTS` (`.mp4`, `.mov`, `.mkv`, `.mxf`, `.mpg`, `.vob`, `.ts`, `.avi` and others), audio and images in `shared/media.py`.
- **Timeouts**: ffmpeg and Whisper have per-call limits in `indexer/indexer.py` (Whisper: 30 minutes per file).
- **Meilisearch index**: `videos` — searchable attributes: `text`, `video_name`, `folder`; filterable: `video_path`, `folder`, `lang`; sortable: `start`.
- **Semantic search**: embedder `default` (source `ollama`, model `OLLAMA_EMBED_MODEL`) configured by the indexer on `videos` and `video_scenes`; Meilisearch vectorizes by itself (including the old archive — no reprocessing). Requires Meilisearch ≥ v1.13 (compose uses v1.15); upgrade from v1.7 via `scripts/migrate-meili.sh`. See `docs/SEMANTIC-SEARCH.md`.
- **Models**: change/list/prune via `scripts/models.sh` (catalog in `presets/models.tsv`; update it after each comparison). Reprocessing scenes uses the `replace_scenes` job option.
- **Video with no audio / no speech**: the indexer checks the audio track (`ffprobe`); without audio, the subtitle step is `skipped` with `checkpoint.reason = "no_audio"` and scenes carry on. With audio, Whisper uses `vad_filter` (`WHISPER_VAD`) and hallucinated phrases ("Legendas pela comunidade Amara.org", "Obrigado por assistir") are discarded; if nothing is left, `reason = "no_speech"`. `/api/transcript` returns `no_audio` when the list comes back empty.
- **Writing to the index**: always via `index_documents()` in the indexer (waits for the Meilisearch task, retries with backoff, fails the step if it persists — the job shows up with retry). Never call `add_documents`/`update_documents` without waiting for the task: with an embedder, Ollama down = the task fails silently.

## Persistence, authentication and ingestion

- **Shared database (`shared/db.py`)**: SQLite in WAL mode (`/data/vidfind.db`, `db_data` volume), shared between `web` and `indexer`.
- **Mandatory authentication (`web/auth.py`)**: email + password with `admin` and `editor` roles (bootstrap via `ADMIN_EMAIL`/`ADMIN_PASSWORD` or the initial setup screen at `/login`).
- **API Keys + OpenAPI (`web/openapi.py`)**: any `/api/*` accepts `Authorization: Bearer vf_<token>` (scopes `read`, `write`, `admin`) and exposes the specification at `GET /api/openapi.json` for Claude/MCP/AI agents.
- **Resumable chunked upload (`/upload`)**: `POST /api/uploads/init` → `PATCH /api/uploads/<id>/chunk` → `POST /api/uploads/<id>/complete` saves to `RAW/`, detects resolution via `ffprobe` and offers only downscales (guaranteeing a `720p`/`1080p` web proxy when there are no `profile_ids`).
- **Samba ingestion (`_inbox`)**: `/api/inbox` lists videos copied over Samba (with a stability check) and `/api/inbox/import` moves them to `RAW/` and queues them.
- **Persistent worker (`indexer/indexer.py`)**: runs continuously (`restart: unless-stopped`), respects `max_concurrent_jobs` (default `1`, atomic claim ready for parallelism), recovers jobs after a power cut (`heartbeat_at`), and supports **pause / resume / cancel / retry** preserving per-step/frame checkpoints.
- **Jobs panel** (`web/static/jobs.js`, on every logged-in page): a right side tab with recent jobs; any element with `data-job="<id>"` opens the panel on it (`VFJobs.link`/`VFJobs.message`). When showing a new job number on screen, use these helpers
- **Multi-language**: primary language (`pt-BR`, `en`, `es`) + additional languages translated via Ollama (`OLLAMA_TRANSLATE_MODEL`), with a scene interval slider from `2s` to `10s`.
- **New pages**: `/login` (`login.html`), `/upload` (`upload.html`) and `/admin` (`admin.html`), plus a live progress banner and a content language selector on `/video` (`video.html`).
