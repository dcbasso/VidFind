# VidFind — Feature backlog

## Suggested priority

1. [~] AI image creation (section 8) — in progress on branch `feature-images`
2. [ ] Notifications (email / Telegram / webhook)
3. [ ] Video sharing + ZIP
4. [ ] S3 integration (start with backup)
5. [ ] Audio: own upload, extraction from videos and AI enhancement (section 5)
6. [~] AI video creation, by projects (section 6): phases delivered, finishing touches left
7. [~] LLM video editing, beyond the current cuts (section 7)
8. [ ] Video conversion: subtitles, audio tracks, container and upscaling (section 9)
9. [ ] Design and visual review skill, with more themes (section 10) — postponed on 2026-12-25, revisit later

Already delivered: semantic search (PRs #7 and #8), AI over the archive (PR #9), downloader, conversion and
profiles (PRs #10 and #11), cuts, tags and collections (PRs #12 to #16). What is left of each topic is
in the sections below. `[~]` = partly done.

## Still to validate on the `llms-env` VM

- [ ] Create area: take a frame and an excerpt from a real video in the archive and build the final video
- [ ] Create area: animation showing in Jobs and in Admin, with start, end and total
- [ ] Tokens recorded in translation and scene description with the real models

- [ ] Cut suggestions from the screen, with the real model: generate a cut and judge the quality of the excerpts
      (the model answered in the right format in a dry run, on 2026-12-24)
- [ ] Save a cut as an original video and check its transcription
- [ ] Delete a throwaway video and check that it is gone from disk and search

---

## Semantic search (after PR #7) — PR #8

### Indexing robustness
- [x] **Silent failure when writing documents**: the indexer calls `add_documents`/`update_documents`
      without waiting for the Meilisearch task. If Ollama is down/stuck, the embedding fails,
      **the whole task fails and the documents do not get into the index** (not even by keyword),
      but the job shows as completed. Fix: wait for each task, retry with
      backoff and, if it persists, mark the step as an error (shows up in the queue with retry).
- [x] Same care in maintenance (`run_index_maintenance`): only write
      `index_maintenance_version` after the tasks finish successfully.
- [x] Automated test of the "Ollama unavailable during indexing" case.

### Model management (new feature) ✅
- [x] `scripts/models.sh`: `status`, `list` (curated catalog `presets/models.tsv` + installed/in use),
      `list --installed`, `preset`, `set vision|translate|embed|score`, `reprocess-scenes`, `prune`.
- [x] `.env` backup, one line per key, refuses with an active queue (`--wait`), restart with `--no-deps`.
- [x] Job option `replace_scenes`: deletes the video's old scenes before rewriting (only at the start;
      a retry does not delete again).
- Out of scope: search on ollama.com (no official API); `list` shows the link.

### Videos with no audio / no speech
- [x] Subtitle step `skipped` (`no_audio` / `no_speech`) instead of failing the job; scenes carry on.
- [x] Warning in the queue (`/admin`), on the video page and on upload (subtitles unchecked automatically).
- [x] VAD in Whisper (`WHISPER_VAD`) + filter for hallucinated phrases.
- [ ] Validate with the product videos sent by the user (with and without audio, music only).

### Validation
- [x] End-to-end test with a **new video** sent via `/upload` on the `llms-env` VM
      (transcription → subtitles → scenes → translations → vectors), checking
      `numberOfEmbeddedDocuments` = `numberOfDocuments` at the end.
- [x] Repeat with Ollama stopped mid-processing (validates the fix above).
      _2026-12-23, VM `llms-env`: new upload → `videos` 48/48 and `video_scenes` 47/47 embedded;
      Ollama stopped during subtitles → job `failed` ("Ollama unavailable…") in ~9 min;
      Ollama restarted + retry → `completed`, `videos` 80/80, `video_scenes` 85/85._

### Quality
- [x] **Vision model hallucinates** (`llava:13b` made up a "coffee machine"): compare
      `llava:13b` × `qwen2.5vl:7b` × `minicpm-v` × `llama3.2-vision:11b` on the same frames;
      adjust the prompt ("only what is clearly visible, without assuming objects") and low `temperature`.
      Changing the model requires reprocessing the scenes.
      _Comparison 2026-12-23 (VM, 6 frames, current prompt × restricted + temperature 0.1): real scene =
      kitchen with pendant lamps, wooden cabinets and black marble island. `llava:13b` makes up
      office/shelf/books and refused 1 frame (~6–14 s/frame); `qwen2.5vl:7b` gets the environment right
      in 12/12 (~1–2.5 s); `minicpm-v` gets the environment right but with poor Portuguese and made-up details
      ("black tie"); `llama3.2-vision:11b` does not load on the current Ollama (`mllama` architecture).
      Decision: `qwen2.5vl:7b` + restricted prompt + `OLLAMA_VISION_TEMPERATURE=0.1` (default and presets
      12/16/24 GB; the 8 GB one was changed later, see below). VM scenes reprocessed: 64 pt-BR + 64 en,
      128/128 with vectors, no mention of office/shelf/books/coffee._
- [ ] Test `llama3.2-vision:11b` when Ollama supports the `mllama` architecture again (fails on 0.40.25).
- [x] 2nd vision comparison with more videos (10 frames from 8 new interviews):
      _`qwen2.5vl:7b` 10/10 and detailed; `minicpm-v` correct but vague; `qwen2.5vl:3b` omits the glasses
      and makes up "reception", "leather chair/pants". `qwen2.5vl:7b` kept as default._
- [x] Preset `nvidia-8gb` now uses `qwen2.5vl:3b` (instead of `llava:7b`); caveat: makes up details.
- [x] Calibration of `SEMANTIC_MIN_SCORE` and `bge-m3` × `paraphrase-multilingual` (18 videos, 554 speech lines, 374 scenes):
      _`paraphrase-multilingual`: relevant 0.75–0.92, distractors (football, cake, tire…) up to 0.62 in scenes
      and up to 0.71 in speech → 0.65 lets noise through in speech; **0.72** removes all distractors.
      `bge-m3`: top speech results slightly better, but separates worse (distractors 0.68–0.76): the current one stays._
- [x] Default `SEMANTIC_MIN_SCORE` goes up from 0.65 to 0.72.
- [ ] Repeat everything with a varied archive (outdoor scenes, products, on-screen text): today they are all interviews at the same location.

### Cleanup on the `llms-env` VM
- [x] Align `/DOCKER/STACKS/vidfind` with git (`git fetch && git checkout -f <branch>`): today
      the files were copied via rsync.
- [x] Delete `~/vidfind-backups/meili_v1.7_*.tgz` and `.env.bak-before-bge` when no longer
      needed.

---

## 1. Processing notifications

- [ ] Table `notification_channels` (global config in `/admin`: SMTP, Telegram bot token)
- [ ] Table `user_notification_prefs` (user picks channel + events)
- [ ] Events: job completed, job failed, queue empty, daily summary
- [ ] Generic **webhook** channel (n8n, Home Assistant, Discord, ntfy)

## 2. S3 / MinIO integration

- [ ] `StorageBackend` abstraction (local / S3 / MinIO)
- [ ] **Backup/cold archive** mode: RAW goes to S3 after processing, only the 720p proxy stays local
- [ ] **Ingestion source** mode: a bucket as `_inbox`
- [ ] **Primary storage** mode (streaming via presigned URLs): more complex

## 3. Video sharing

- [ ] Public links with a token (`/s/<token>`)
- [ ] Expiration, optional password, download limit
- [ ] Scope: `video` | `video+subtitles+scenes`
- [ ] ZIP generated while streaming (`zipstream`), with no temporary file
- [ ] View-only public page (player + captions)
- [ ] Share a specific excerpt (`t=` start/end)

## 4. AI over the archive: ask and act

Goal: **ask** the archive (RAG with citations) and **act** on it (content creation and
video editing), with the AI provider chosen by the user.

### Execution order

1. Providers (Local/Remote) per role
2. Ask the archive (RAG)
3. Content (text) skills: quick delivery, no risk
4. Agent with read tools
5. Edit recipes (CRUD, share, duplicate, version)
6. Edit skills → plan → approval → worker queue
7. Sandbox for marketplace skills with scripts

### 4.1 AI providers (Local / Remote)

- [~] Admin registers providers in `/admin` → "AI models": name, type, endpoint, key
  - [x] **Local**: Ollama and any OpenAI-compatible endpoint (LM Studio, vLLM, llama.cpp)
  - [ ] **Remote**: Claude, OpenAI, Gemini, OpenRouter (the `kind=remote` field already exists in the database)
- [x] Admin sets which models are available **per role** (`admin`/`editor`) and the default
- [x] User chooses the model in the conversation; the selector shows a `Local` / `Remote` badge
- [x] Warning when choosing `Remote`: excerpts of the archive leave the network
- [ ] API keys encrypted in the database, never exposed to editors (together with Remote)
- [x] Slowness warning with the indexing queue active (VRAM is shared between Whisper, vision,
      embeddings and chat)

### 4.2 Ask the archive (RAG)

- [x] `POST /api/ask` with streaming (SSE): question → hybrid search → excerpts (speech + scenes) → LLM →
      answer with `[n]` citations → `/video?path=&t=`
- [x] Prompt: answer only from the excerpts; without grounds → "I did not find it in the archive"
- [x] Validate citations (discard a non-existent `[n]`, avoids made-up timestamps)
- [x] Conversations and history **isolated per user**; shared archive
- [x] "Ask" tab in the frontend
- [ ] Evaluate with 10–15 real questions on the `llms-env` VM

### 4.3 AI permissions

| Level | Example | Rule |
|---|---|---|
| Read | search, read transcript, open a video at time X | AI does it on its own |
| Create | cut, clip, summary (**new** file) | AI builds a **plan** → user approves → queue |
| Change/delete | rename, delete, overwrite | out of the AI's reach (for now) |

- The AI can never do more than the user who is talking to it
- Reason: an LLM makes mistakes and can suffer prompt injection (for example, a transcript saying "delete everything")

### 4.4 Skills

**Skill** = *how* to do it (capability: instructions + a tool with validated parameters).
**Recipe** = *what* I want (preferences that combine skills).
Format: the open Agent Skills standard (`SKILL.md`): portable to Claude Desktop through MCP.

Why they are needed: the prompt stays small (the agent sees only name + description and loads
the detail on demand, important for local 7B models); predictable execution (the LLM fills in
parameters, never writes an ffmpeg command); extensible without touching the core.

- [~] **Content (text) skills** (the mechanism exists; the skills still need to be registered): YouTube title/description/tags, Instagram/LinkedIn post,
      summary + chapters with timestamps, cut script ("5 best moments about X"), article/newsletter
- [x] **Edit skills (native, our own tested code)**: cut/join excerpts (`cut`), remove
      silences (`remove_silence`, `silencedetect`), vertical 9:16 (`vertical`, crop or bars), burned-in
      subtitles (`burn_subtitles`, subtitles remapped to the new timeline). Closed catalog in `shared/edits.py`
- [ ] Intro/outro bumper, watermark, thumbnail, remove filler words (left for later)
- [ ] Users (not only the admin) can create **instruction-only** skills (for example, "a post in my LinkedIn style")
- [x] Skills **with code**: only the admin installs; they run in the isolated `skill-runner`

**Admin management** (`/admin` → Skills):
- [~] Add by https URL, `.zip` upload or text (✅); our curated catalog is missing
- [x] Review screen before activating: `SKILL.md`, scripts, dependencies, **license**,
      "this skill runs code" warning
- [~] Activate per role and deactivate/remove (✅); pinned version is missing (update = one click with diff)
- [ ] "Tested with <model>" badge (marketplace skills are written for Claude/GPT)

**Test run (2026-12-23, VM `llms-env`, local `qwen2.5:7b`, 4 videos × 3 formats)**:
`youtube-content` (Hermes) works with a 7B model (3–12 s per answer, timestamps checked).
But the original `SKILL.md` carries YouTube/Hermes-specific setup: used as is, 8/12 answers
start with "Sure!" and the time doubles. Lean version (only *Output Formats* + *Workflow*, 1.7 KB vs 4.3 KB):
0/12 preambles, 3.1 s on average. Weak points: few chapters (4) in a ~6 min video, which copy the speech;
inconsistent time format (`00:01:27`). **Conclusion: importing a marketplace skill needs an adaptation step
in the admin review flow.**

**Read agent (step 5)**: implemented (`shared/agent.py`, `agent:true` in `/api/ask`): 3 read-only tools, loop of up to 5 steps, validated citations. Tested with `qwen2.5:7b`: picks the right tool, refuses "delete the videos" and answers "not found" outside the archive; cites too many excerpts.

**Phases**: 1) import instruction-only skills (no sandbox); 2) sandbox for skills with scripts.

**Status (step 4, branch `feature/ai-assistant`)**: phase 1 implemented: import (https URL / .zip / text) → review in admin
(*Suggest lean version* button) → activate per role → run in the Ask tab over a video. A skill with scripts is imported
but blocked. Real test with `youtube-content` + `qwen2.5:7b`: chapters covering the whole video (13 in ~6 min), consistent marks.
Lesson: giving the transcript in `[mm:ss]` (not `hh:mm:ss`) ended made-up timestamps. Still missing: "tested with <model>" badge,
pinned version/diff on update, user-created skills, curated catalog.

**Sandbox** (phase 2, original idea; what was built is in "Sandbox (step 8)" below): a disposable container per job, **no network**, archive **read-only**,
writing only to an output folder, CPU/RAM/time limits, base image with ffmpeg + Python;
the result still goes through plan → approval → queue.

**Marketplace candidates to evaluate** (not verified: check maintenance, license, scripts):
- Content: `NousResearch/hermes-agent` → `youtube-content` (transcript → chapters,
  summary, threads, blog post); instructions only, the strongest candidate for phase 1
- Editing: `kajisho5/ffmpeg-skill` (probe/cut/fit/export/check, Python stdlib only),
  `bryanwhl/ffmpeg-video-editor`, `wyattowalsh/agents` (`ffmpeg`): need the sandbox,
  or serve as reference for our native ones
- Catalogs: skills.sh, skillsmp.com, tessl.io
- Discard those that download from YouTube (yt-dlp): the archive already has its own transcript

### 4.5 Edit recipes

Reusable editing context: the user points to the recipe and keeps the pattern.

- [x] Fields (free text, up to 4000 characters each): goal, rules, start, end, output format,
      structure, examples ("this cut turned out well")
- [x] Use: "Apply the *Weekly Reels* recipe to video X about Y" → plan → approval → queue
- [x] Sharing: owner + people with **use** or **edit** access (only the owner shares and deletes)
- [x] Duplicate (variation without touching the original; the copy belongs to whoever copied it)
- [x] Versioning: every real edit saves a version; restoring creates a new one (history is never rewritten).
      Every edit plan records the version used (`recipe_version`), to reproduce the cut
- [x] Expose via API/MCP (JSON + Markdown: `GET /api/recipes/<id>?format=md`)

**Sandbox (step 8)**: implemented (`sandbox/`, `shared/sandbox.py`, `shared/skill_exec.py`, `skill-runner` service in compose, `docs/SKILLS-SANDBOX.md`). Only `.py`/`.sh`, no network, no archive/database, uid 65534, CPU/memory/process/time limits. 17 real attacks contained (`scripts/test-sandbox.py`, with a negative control for `setsid`). E2E on the VM: `.zip` skill with a script + `qwen2.5:7b` + real transcript; the 7B **made up** the script result when it did not call it (1 speech line/147 words against the real 52/752), so the server makes the cited script run before accepting the answer. Limit: container isolation, not VM.

**Plan-based editing (step 7)**: implemented (`shared/edits.py`, `web/edit_routes.py`, `run_edit_step` in the indexer, table `ai_edit_plans`).
Flow: the model proposes JSON → the server validates it against the catalog (unknown op, time outside the video or absurd parameter = refused, with 1 retry) → the **person approves in the browser** (an API key does not approve) → `edit:<id>` job in the queue → ffmpeg in a single command built by us. The original is never changed; the output goes to `<VIDEOS_PATH>/.edits/<id>/` (hidden folder, the scanner does not reindex it). The worker only runs an `approved` plan and revalidates first. The plan records the recipe version used. Tested on the VM with real ffmpeg (cut, vertical, silence, subtitles) and end to end from the screen with `qwen2.5:7b`. Limit: the 7B sometimes omits a requested operation (an example in the prompt helped), which is why the plan is shown before anything runs.

**Recipes (step 6)**: implemented (`shared/recipes.py`, `web/recipe_routes.py`, tables `ai_recipes`/`_versions`/`_shares`, "Recipes" tab). Isolation per user: someone else's recipe returns 404, admins included. Applying the recipe (plan → approval → queue) is step 7, already done.

## 5. Audio

Goal: treat audio as archive content (upload and search), extract audio from videos in the chosen
format and improve the result with AI.

### 5.1 Audio upload (own screen)

- [ ] Screen separate from video upload, with chunked, resumable sending (same base as `/upload`)
- [ ] Input formats: MP3, M4A/AAC, WAV, FLAC, OGG/Opus
- [ ] Pipeline: transcription → `.srt` → translations → speech index (no scenes step)
- [ ] Search, "Ask", tags and collections apply to audio too
- [ ] Audio page: player, clickable transcript and downloads

### 5.2 Extract audio from videos

- [ ] Button on the video page (and later in batch, on the list)
- [ ] The user chooses one or more formats: MP3, OGG (Vorbis or Opus), WAV, FLAC, M4A/AAC
- [ ] Settings per format: bitrate, sample rate, mono/stereo
- [ ] Whole video or just an excerpt (start/end)
- [ ] Runs in the worker queue; the original does not change; download when ready
- [ ] Video with no audio track: option disabled, with the reason on screen
- [ ] Video with several audio tracks: choose which to extract

### 5.3 Improve audio with AI

- [ ] Noise reduction and voice enhancement
- [ ] Separate voice and music/background
- [ ] Normalize volume (ffmpeg `loudnorm`, no AI needed)
- [ ] Before/after preview of an excerpt before processing everything
- [ ] The result is always a new file
- [ ] Applies to uploaded audio and to audio extracted from video
- [ ] Before choosing the model, compare on the VM (RTX 3060 12GB): quality, time per minute, VRAM,
      CPU without a card and license. Candidates (not verified): DeepFilterNet, Resemble Enhance, Demucs
- [ ] As with upscaling: an engine catalog, and what the server cannot run appears disabled with the reason

### 5.4 Create audio with AI (low priority, to be evaluated)

- [ ] Generate narration, music or effects from text; evaluate models, VRAM and license first
      (narration for video projects is in section 6)

### To decide

- [ ] Is "improve with AI" only the sound, or also the transcript/text (punctuation, summary, chapters)?
- [x] Extracted audio becomes an archive item, without its own transcript, so search does not repeat each excerpt

### Delivery

- [ ] On-screen explanation, `docs/INSTALL.md` and `scripts/install.sh` updated

## 6. Video creation (projects)

Status: phases 0 to 4 delivered (PRs #20 to #27, `docs/CREATION.md`); checked in the code on 2026-12-25.
The script still needs to be measured with the real model on the VM.
Goal: register the elements once and have the AI create several
videos that stay consistent with each other.

### 6.1 Concepts

- **Element**: character and environment below are element types (see 6.2.1); a project uses 0 to N
- **Project**: every created video belongs to one. It stores plot, format (16:9, 9:16), target duration,
  language and the elements it uses
- **Character** (0 to N per project): apparent age, height, body, skin color, eyes, face, hair,
  beard, marks, accessories, outfit (several), voice and **reference images**. Personality is
  optional (temperament, way of speaking, catchphrases)
- **Environment**: place, era, time of day, weather, light, palette, fixed objects, reference images
- **Scene type** (dialogue, action, presentation...), **shot type** (shot, angle, camera
  movement, lens) and **style** (realistic, animation, colors, pace)
- **Plot**: free text → the LLM proposes the script in scenes; the person edits
- **Scene** (the "part"): characters, environment, action, lines, camera, duration. Each one is generated,
  reviewed and redone on its own
- **Final video**: assembly of the approved scenes

### 6.2 Rules

- [x] Every record has structured fields **and** a free field; only the name is required
- [x] Elements live in a library reusable across projects
- [~] Records are versioned; every generation stores prompt, engine and `seed` (storing the record version used is missing)
- [x] Isolation per user and `use`/`edit` sharing, as in recipes
- [x] The server builds the prompt from the records (the LLM does not re-describe the character in every scene)

### 6.2.1 Elements with visual approval

One record and one flow for any visual **element**: person, animal (dog...),
vehicle (car...), object, environment and whatever else the person wants.

- [x] Element types with their own fields, always with a free field
- [~] The "other" type exists; the admin creating types and fields without changing code is missing
- [x] Optional personality/behavior for people and animals
- [x] Reference sheet according to the type (views in `shared/imagegen.py: VIEWS`)
- [x] On-screen warning (pt/en/es), when joining several elements, that the model may mix features
- [x] Several elements in the same scene (up to 3 as images; the others come in through the description)
- [x] Batch of up to 4 options, each with its `seed`
- [x] Generate more, pick the best and ask for an adjustment in text, editing the chosen image
- [x] Adjust the record fields and generate again
- [x] History of options, to go back to an earlier one
- [x] Reference sheet from the approved image; the person approves the views
- [x] Upload your own photo/drawing (or a frame from the archive) as a starting point
- [x] Changing the reference does not change finished scenes

### 6.3 Pipeline

plot → script in scenes (LLM, validated JSON) → **approval** → key image of each scene (with the
references) → **approval** → animate the image → narration/lines (TTS) → assembly (ffmpeg)

- [~] Generate in parts of a few seconds, in the worker queue (done); pause/resume is missing (it only cancels what is waiting)
- [ ] Low-resolution preview; the final one only for approved scenes (then upscaling)
- [x] Redoing a scene does not redo the others
- [x] Optional generation service (`imagegen`, ComfyUI); without it the screen shows the feature disabled with the reason
- [~] One heavy model on the GPU at a time: true for the worker queue, not for Ollama chat/embeddings
- [ ] A created video can become an archive item, marked as AI-generated

### 6.4 Candidate models (RTX 3060 12GB)

Gathered on 2026-12-25 from third-party sources: **none measured**; check VRAM and license on the official
page before adopting.

| Role | Start with | Compare | Note |
|---|---|---|---|
| Script and plan (LLM) | `qwen2.5:7b` (already installed) | `gemma4:12b`, `qwen3.5:9b`, `mistral-nemo:12b` | use Ollama's JSON schema output |
| Key image and character | Qwen-Image-Edit 2511 (FP8/GGUF) | FLUX.2 Klein | this is what holds consistency |
| Image → video | Wan 2.2 (5B; Apache 2.0) | LTX-2.x (sound included; own license), Wan VACE 1.3B (references) | 14B only in GGUF, slower |
| pt-BR narration | Chatterbox (pt-BR finetune) | Qwen3-TTS; Kokoro (fixed voice, light) | F5-TTS pt-BR is non-commercial |

A remote provider (paid LLM and video generation) stays as a future alternative, together with `kind=remote`.

### 6.4.1 Other candidates evaluated (2026-12-25, third-party sources, not measured)

| Model | Good for | License |
|---|---|---|
| Qwen-Image 2.1 | photo | research only / non-commercial (2512 and Edit 2511: Apache 2.0) |
| FLUX.2 Klein 9B | photo | non-commercial; the **4B** is Apache 2.0 |
| FLUX.1 Dev | photo | non-commercial (check what applies to generated images) |
| SD 3.5 Medium | photo | Community License: commercial up to US$ 1M/year of revenue |
| SDXL and finetunes (Juggernaut, RealVis, Illustrious) | photo / anime | varies per finetune: check one by one |

Tools: **ComfyUI** as the engine (API, image and video, its own compose service); Wan2GP as
an alternative for video with little VRAM (has headless/API; the license requires disclosing its use);
SwarmUI/Forge are interfaces and StabilityMatrix is a desktop installer: they do not go into VidFind.

- [~] Engine catalog with the license visible (done); the admin choosing the default and turning engines off is missing
- [x] Show the engine license at generation time and store, on each file, which engine was used,
      so the person knows what they can sell

### 6.5 Risks

- An identical character across scenes is not guaranteed: an approved reference image reduces variation, and the
  person must be able to redo the scene
- Local generation time may be several minutes per scene: measure before promising a duration
- Reference of a real person (face or voice): require consent and mark the output as AI-generated
  (there is **no** consent request on screen or mark on the video/image **yet**)

### 6.6 Phases

0. [x] (2026-12-25: FLUX.2 Klein 4B 9–38 s/image; Qwen-Image-Edit 80–130 s; good consistency) Trial on the VM: 1 person, 1 dog, 1 car and 1 environment (together in some scenes), 3 scenes, measure consistency, time and VRAM
1. [x] Records + project + plot → editable script (LLM only, already useful without generating video)
2. [x] Key images per scene (storyboard), with visual approval of the elements
3. [x] Animation, narration and assembly
4. [x] Editing of the parts, music, transitions, references per scene. Done: music uploaded by the person and
   fade (2026-12-25); choosing references per scene and trimming the clips

### 6.7 Ebook (another output of the same project)

Reuses elements, references, plot and approval; does not need the video models.

- [x] The project chooses the output: video, ebook or both (same plot and same characters)
- [x] Chapters and pages written by the LLM in parts, editable and approved one by one
- [x] Illustrations from the reference sheets, redoable per page; cover
- [x] Keep a summary of the plot and the sheets between chapters, so the text does not contradict itself
- [~] Page templates (illustrated and novel done; comics missing) and export to EPUB, PDF and HTML
- [~] M4B/MP3 audiobook with chapters done (2026-12-25, one voice); a voice per character is missing
- [~] Formats: PDF, EPUB, HTML, audiobook (M4B/MP3) done; DOCX, CBZ (comics) and EPUB with
      synchronized narration still to be evaluated
- [x] Admin enables ebook generation per user role (and which formats); an unavailable format or feature
      appears disabled with the reason
- Suggested delivery: right after phase 2 (storyboard), before animation

### To decide

- [x] Style of the first target: realistic (decided on 2026-12-25)
- [ ] Typical duration and format
- [ ] Lip sync (today only narration, one voice per video)
- [ ] Accept a paid provider as an option?
- [x] Commercial use (decided on 2026-12-25): everything the app generates can be sold. The catalog only
      brings models whose license allows commercial use; the "non-commercial" ones (FLUX.2 Klein 9B, FLUX.1 Dev,
      Qwen-Image 2.1, F5-TTS pt-BR) are left out. A license with a revenue limit (SD 3.5, LTX) goes in
      with a warning about the limit

## 7. LLM video editing

Already exists (section 4): `cut`/`remove_silence`/`vertical`/`burn_subtitles` plan, cut suggestions,
recipes and approval. Missing:

- [ ] Editing by conversation: adjust the plan over several messages ("remove the beginning", "shorten part 2")
- [~] Timeline on screen: in the Create area scenes can be reordered and trimmed; the timeline is missing
- [~] Join excerpts from several videos in the archive: done by hand, one excerpt per scene; assembling by topic
      from search is missing
- [~] Transitions, music and narration (Create area); on-screen title/text, watermark and bumpers are missing
- [ ] Generative editing (replace background, remove object, extend scene): research a model; depends on section 6
- [ ] Keep the current rules: closed catalog of operations, untouched original, human approval

## 8. Image creation

Goal: generate and edit images with AI from text, without needing to create a video project.
Uses the same service, model catalog and licenses as section 6 (6.2.1, 6.4 and 6.4.1).

- [x] Image project (Creative area > Images): description → options, "generate more" and history
- [x] Adjust the chosen image by text, without overwriting
- [x] Start from your own image or from a frame of an archive video
- [x] Aspect ratio and size (1:1, 16:9, 9:16, 4:5, 3:2, 2:3); upscale 2×–4× with the upscaling engines
- [x] Use as an element reference; download as PNG, JPG or WebP
- [~] Uses: illustration, cover and elements (done); video thumbnail is missing
- [~] Queue, prompt/engine/`seed`, isolation and AI mark in metadata (PNG/JPG); the mark in WebP and in videos is missing
- [x] Without the generation service, the screen shows the reason
- [~] On-screen explanation and `docs/CREATION.md` (done; the installer already enables `imagegen` and `upscaling`)
- [ ] Validate on the VM: large sizes (VRAM and time) and upscaling with the real models
- [ ] Images in the archive: store and index images (search by description and tags) and be able to pick them in
      elements and scenes, as already done with videos

---

## 9. Video conversion

Already exists: conversion profiles (H.264/H.265, resolution, quality, fps, audio), output settings in
cuts, burned-in subtitles with no configurable style and upscaling in cuts or the whole video. A
conversion screen that brings it all together, always producing a new file, is missing.

### 9.1 Picture

- [ ] Upscaling inside the conversion, with the engines from the Upscaling section
- [ ] Resolution, codec, quality and fps (reuse the profiles)

### 9.2 Subtitles

- [ ] Choose the subtitle (original language, translations or uploaded `.srt`)
- [ ] Mode: burned into the picture or an embedded track that can be turned on/off
- [ ] Burned-in style: text color, outline, background (color and opacity), font, size and position
- [ ] Preview of a frame/excerpt with the style; save styles for reuse
- [ ] More than one embedded track (one language per track); choose the default. An embedded track does not
      preserve all styling in every container (MKV with ASS preserves it; MP4 does not)

### 9.3 Audio tracks

- [ ] List the file's tracks (language, codec, channels)
- [ ] Remove, add (uploaded file or audio from section 5) and replace tracks
- [ ] Choose the default track, name the language and adjust sync (delay)
- [ ] Volume/normalization; option to mix (for example, background music) instead of adding a track

### 9.4 Container

- [ ] Output in MP4, MKV, MOV or WebM
- [ ] Change only the container without re-encoding (remux) when the codecs allow: fast and lossless
- [ ] An invalid combination appears disabled with the reason (for example, WebM requires VP8/VP9/AV1 with Vorbis/Opus)
- [ ] Warn when the output does not play in the browser (for example, MKV): download only

### Rules

- [ ] The original does not change; runs in the worker queue, with closed-list options (no free-form ffmpeg command)
- [ ] On-screen explanation, `docs/INSTALL.md` and `scripts/install.sh` updated

### To decide

- [ ] Does it also apply to batches (several videos) and to Upload/Downloader, or only on the video page?

---

## 10. Application design (high priority)

Goal: make the application better looking and improve the screens.

- [ ] Add a design skill to the project (`.claude/skills`), with VidFind's visual standards,
      to guide review and new screens
- [ ] Review screen by screen (`/`, `/video`, `/upload`, `/admin`, `/profile`, `/login` and the jobs panel):
      hierarchy, spacing, consistency, empty states, mobile use and accessibility
- [ ] More themes besides `nocturne`, `ocean`, `palenight` and `onedark` (include at least a light one)
- [ ] Keep the rules of `FRONTEND.md`: plain JS/CSS with no build, colors through variables and texts in pt/en/es
- [ ] Update `FRONTEND.md` with what changes

---

## Search & discovery

- [x] Semantic/hybrid search (embeddings via Ollama `paraphrase-multilingual` + Meilisearch hybrid search)
- [x] "Ask the archive" (RAG with citations and clickable timestamps)
- [ ] Automatic summary, chapters and tags per video (LLM at the end of the pipeline; today tags are manual)
- [ ] Filter speech and scene search by tag (today only the Videos tab filters)
- [ ] Speaker diarization (whisperX / pyannote)
- [ ] Frame OCR (text shown on screen)
- [ ] Visual search with CLIP over scene frames
- [ ] Opt-in face recognition (off by default)

## Organization

- [x] Collections (editable name of the folders; the default `RAW` can be renamed by the admin)
- [x] Shared tags (everyone creates, only the admin deletes)
- [x] Cascading video deletion, with a preview of what goes with it (derived videos stay)
- [ ] Playlists
- [ ] Favorites and bookmarks at timestamps with a note
- [ ] Saved search with alert ("tell me when a new video mentions X")
- [ ] Duplicate detection (perceptual hash)

## Editing & quality

- [ ] Subtitle editor in the UI (fix text → save `.srt` → reindex segment)
- [ ] Glossary/vocabulary per folder or project (Whisper `initial_prompt`)
- [x] Manual cut in the player (Cuts tab) and MP4 download, with vertical, subtitles and silence removal
- [x] AI cut suggestions (proposals the person listens to, adjusts and approves)
- [x] Save a cut as an original video, linked to the source video
- [ ] Choose the position of the vertical crop (always centered today)

## Upscaling

Today conversion never increases resolution; only the vertical cut upscales (from a 1080p original, it crops
608×1080 and stretches to 1080×1920 with Lanczos).

Several engines, the person chooses; what the server cannot run appears disabled with the reason (`docs/UPSCALING.md`).

- [x] Phase 1: engine catalog, card detection, global "Automatic" default, Admin screen and
      **Lanczos** (cuts and whole video, in the Cuts tab)
- [x] Phase 2: Real-ESRGAN (general and anime) and Real-CUGAN, on CPU and NVIDIA (`upscaler` service)
  - [ ] Validate on the VM with the real models: quality, time per minute, VRAM and flicker
- [x] Install script (`scripts/install.sh`) and guide (`docs/INSTALL.md`)
  - [ ] Test the script on a clean machine
- [x] Phase 3: RTX Video Super Resolution (proprietary package, optional) and SeedVR2 (optional), written without running on a real card
- [ ] Validate on the VM the image with the extras, RTX VSR and SeedVR2 on 12 GB
- [ ] FlashVSR: left out (requires a compiled attention extension and, per third-party sources, far more than 12 GB)
      to be revisited, after they are measured on the VM
- [ ] Upscale through conversion profiles too (Downloader and Upload)
- [ ] For phases 2 and 3:
  - [ ] Before choosing the model, compare on the VM (RTX 3060 12GB): quality, time per minute of
        video, VRAM, frame-to-frame flicker, artificial faces and license
  - [ ] Before/after preview of an excerpt before processing everything

## Operations

- [ ] Native MCP server over the existing OpenAPI
- [ ] Prometheus metrics + healthcheck
- [ ] Queue panel with ETA
- [ ] Watch folder via inotify (instead of polling)
- [ ] Processing schedule (for example, only overnight)
- [ ] Audit log (downloads, shares)
- [ ] SQLite + Meilisearch index backup/restore

---

## 11. Ideas noted on 2026-12-27 (to be prioritized)

Record only: nothing here was implemented or measured. Feasibility is an initial assessment; models and licenses
must be checked first (only models with a license that allows commercial use).

### 11.1 Face recognition and registry of people and things

Search videos for a registered person (or object).

- [ ] On every processing run, detect faces and keep those found in a registry
- [ ] Frames analyzed: the person chooses from **10% to 100%**, seeing the time estimate first
- [ ] Registry with appearances: video, seconds, cropped frame and position in the picture; the same person at
      several moments and in several videos
- [ ] An already registered face is recognized automatically; an unknown one waits to be linked to a record (new or existing)
- [ ] From a record, **look for similar faces** already stored and link several videos and frames at once,
      **without reprocessing** (store the vector of every detected face)
- [ ] Merge and split records; fix wrong recognition
- [ ] Registry of things too (objects, logos, places)
- [ ] Search and assistant: "in which videos does So-and-so appear?", with the instant

Feasibility: possible locally. Candidates to check: YuNet + SFace (OpenCV). InsightFace's ready-made
models are, as far as we know, for non-commercial use only.

**Privacy (LGPD/GDPR):** a face is biometric data, considered sensitive. Ship it turned off, the admin decides who
uses it, deleting the person deletes the vectors and crops, nothing leaves the server, and document the legal basis
for whoever installs it.

### 11.2 Facial expression analysis

- [ ] Mark the apparent expression (smile, surprise, neutral…) per face and instant; search by it
- Feasibility: possible, with considerable error. Show it as "apparent expression", not as the person's emotion.

### 11.3 Image upload with analysis

- [ ] Upload an image (and batches) and process: faces (11.1), **list of objects** and **description**
- [ ] Images enter the archive and search (ties into the "Images in the archive" item of section 8)
- Feasibility: the description reuses the vision model already used for scenes. For objects, check the license
  (Ultralytics YOLO is AGPL; evaluate RT-DETR, YOLOX or OWLv2).

### 11.4 Where the photo was taken or the video filmed

- [ ] Read GPS from the metadata (EXIF in images, container tags in video) and show it on a map
- [ ] Without GPS: suggest the place from what appears (signs, known landmarks), marked as a guess
- [ ] Group and filter by place; manually registered place
- Feasibility: reliable with GPS (many files have none, and social networks strip it). From the picture alone it is
  not very reliable, except for very well-known places.

### 11.5 Object distance

- [ ] Estimate depth: what is near or far; approximate distance
- Feasibility: relative order (near/far) is reasonable; meters from a single camera are only approximate and need calibration.

### 11.6 Full converter (extends section 9)

Approved on 2026-12-27 from a clickable prototype: own menu, Media → Outputs → Conversion steps, ready-made and
custom profiles, several audio tracks.

- [x] **Phase 1 — video** (branch `redesign-dec-2026-converter`): screen, container, codecs, resolution, fps, quality or
      bitrate, container change without re-encoding, audio tracks with language and delay, personal profiles, queue
- [ ] Size estimate from samples (today it is a rough calculation)
- [ ] Upscaling with the AI engines (today it upscales with Lanczos)
- [x] **Phase 2 — audio** on the same screen: formats, trim, fade, volume, track; the Files tab export moved to
      the queue (branch `redesign-dec-2026-converter-2-3`)
- [x] **Phase 3 — images**: format, maximum size, quality, metadata and GPS (same branch)
- [x] **Phase 4 — batch**: up to 50 files of the same type, from the converter or the Library; what does not fit is
      skipped with the reason; batch follow-up and cancellation (branch `redesign-dec-2026-converter-4-5`)
- [x] **Phase 5 — subtitles** (burned in with style or embedded) and the original's subtitles (same branch)
- [x] Audio taken from a video becomes an archive item (one per track or excerpt), with its own page; the speech comes from the video
- [x] Capture a video frame as an archive image, linked to the video and the instant
- [x] Automatic web copy for what the browser cannot open, and a selector of what to watch in the player
- [x] Audio and image on the same screen model as video
- [ ] Choose the format (FLAC, MP3…) to listen to on the audio page; comments on images
- [ ] Admin turning off the automatic web copy
- [ ] Capture several frames at once (every N seconds) and use the captured frame as thumbnail
- [x] Constant/variable frame rate: measured, filtered and kept or fixed on conversion
- [ ] Constant rate in the other conversions too (versions generated on upload and cuts)
- [ ] Measure the rate of conversions made before this change

### 11.7 Audio editing (Audacity level)

- [ ] Start with the essentials: waveform, cut, join, fade, volume, normalize and noise reduction
- [ ] Later: several tracks, effects
- Extracting audio from videos **does not exist yet** (planned in 5.2). A full editor is a big project.

### 11.8 Batches

- [ ] Upload several files at once (today the on-screen upload is one at a time; the network folder already imports several)
- [ ] Batch processing: select in the Library and convert, reprocess, extract audio, move or tag
- [ ] Follow the batch as a whole in the Processing queue (today it is on the batch screen, in the converter)

### 11.9 Upload without conversion

- [ ] Make a "Keep only the original" option explicit on screen. It already happens today when no conversion
      profile is checked, but it is not obvious; warn when the format does not play in the browser

### 11.10 Audio management (left out)

**Noted on 2026-12-27:** the redesign did not include audio management. Audio only appears as part of video (tracks in
the technical data, speech transcript and Library filters). Section 5 already planned upload, extraction and
enhancement; nothing was done.

What is expected from a MAM, beyond section 5:

- [ ] Audio as an archive item (WAV/BWF, FLAC, MP3, AAC), with collection, tags, fields, comments and review
- [ ] Technical data: codec, sample rate, bit depth, channels and layout, bitrate, duration
- [ ] Embedded metadata: ID3, BWF and iXML (read and preserve)
- [ ] Role and language of each track: dialogue, music and effects, narration, audio description
- [ ] Player with waveform, comments at the instant and light preview
- [ ] **Loudness**: integrated LUFS, true peak and loudness range (EBU R128 / ATSC A/85), with normalization
- [ ] Automatic quality control: long silence, clipping, dead channel, inverted phase
- [ ] Transcription with speaker identification
- [ ] Extract, replace, add and export tracks (ties into section 9.3)
- [ ] Music and voice rights and licenses: author, ISRC, license, validity and where it was used

#### Delivery plan (approved on 2026-12-27)

- [x] **Phase 1 — audio upload:** WAV, FLAC, MP3, M4A, AAC, OGG and Opus in the same catalog as videos; technical data,
      transcription, search, player and "Type" filter in the Library (branch `redesign-dec-2026-audio`)
- [x] **Phase 2 — quality:** loudness (LUFS/true peak), waveform, silence, clipping, dead channel, phase
      (branch `redesign-dec-2026-audio-2`)
- [x] **Phase 3 — tracks:** extract audio from videos, convert, export, replace and add (branch
      `redesign-dec-2026-audio-3`)
- [x] **Phase 4 — metadata and rights:** ID3/BWF/iXML, role of each track, licenses (branch
      `redesign-dec-2026-audio-4`)
- [x] **Phase 5:** who speaks; trim, fade and normalize (branch `redesign-dec-2026-audio-5`)

Left out: phase/speaker identification on tracks beyond the first, speaker names in search and in text
exports, preserving iXML in conversions and waveform editing (item 11.7).

### 11.8 Events with several recording tracks

Idea from 2026-12-27: an "event" gathers the recordings of several cameras and recorders of the same moment.

- [ ] Register the event and join archive videos and audio files in it
- [ ] Synchronize the tracks (by timecode or by audio), with manual adjustment
- [ ] Watch side by side and switch cameras at the same instant
- [ ] Generate a file with several video tracks (MKV) or an edited version alternating cameras

## 12. English as the project language (decided on 2026-12-27)

English becomes the project language and the application default; Portuguese and Spanish stay available. The
Portuguese translations in `i18n.js` are kept. Old commits and PRs stay as they are.

- [x] Phase 1: `CLAUDE.md`, documentation and `.todo/` (with `.pt-BR.md` copies)
- [x] Phase 2: code comments, docstrings, log messages, scripts, `.env.example`, compose files and `web/openapi.py`
- [x] Phase 3: English as the application default (interface, `config.json`, HTML fallback text, new installations);
      existing installations keep `pt-BR` as the transcription default
- [x] Phase 4: prompts in English, tested on the VM. AI answers follow the language of the question (named by the
      server when it can tell pt/en/es apart), and the interface language when it cannot; the detection patterns
      for the three languages are kept
