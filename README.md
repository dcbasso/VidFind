<p align="center">
  <img src="web/assets/logo.png" alt="VidFind" height="56">
</p>

# VidFind — Video Archive Search

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Search your video archive by what was said or what was seen. Powered by Whisper (speech-to-text), a local vision model (scene description) and Meilisearch — returns timestamped results with in-browser playback. Fully self-hosted.

## Structure

```
VidFind/
├── docker-compose.yml     ← base stack (CPU)
├── docker-compose.gpu.yml ← NVIDIA overlay
├── presets/               ← model choices per hardware profile
├── .env                   ← configure here
├── indexer/
│   ├── Dockerfile
│   └── indexer.py         ← transcribes + indexes
├── downloader/            ← yt-dlp worker (YouTube, Instagram, TikTok…)
└── web/
    ├── Dockerfile
    ├── app.py             ← Flask API
    └── templates/
        └── index.html     ← search interface
```

## Configuration

### 1. Create `.env` and pick a hardware profile

```bash
cp .env.example .env                  # fill in VIDEOS_PATH, MEILI_MASTER_KEY, SECRET_KEY, admin
cat presets/cpu.env >> .env           # no dedicated GPU
# or: cat presets/nvidia-12gb.env >> .env   (see "Hardware profiles" below)
```

See `.env.example` for all available options.

## Hardware profiles

| Profile | Preset | Notes |
|---|---|---|
| CPU only | `presets/cpu.env` | Works anywhere; slow, so let it index overnight |
| NVIDIA 8 GB | `presets/nvidia-8gb.env` | estimated |
| NVIDIA 12 GB | `presets/nvidia-12gb.env` | validated on an RTX 3060 12GB |
| NVIDIA 16 GB | `presets/nvidia-16gb.env` | estimated |
| NVIDIA 24 GB | `presets/nvidia-24gb.env` | estimated |

The NVIDIA presets enable `docker-compose.gpu.yml` through `COMPOSE_FILE`. They need the NVIDIA driver and the NVIDIA Container Toolkit on the host. See **[docs/GPU.md](docs/GPU.md)** for setup, verification and troubleshooting.

---

## First run (installation)

Quick way (server with Docker): `scripts/install.sh` creates `.env`, picks the hardware preset, starts everything and
pulls the models. Guide: [docs/INSTALL.md](docs/INSTALL.md). The manual steps follow.

### 2. Start base services

```bash
docker compose up -d meilisearch whisper-worker web
```

Wait ~30 seconds for the services to start.

### 3. Pull the vision model

```bash
docker compose exec ollama ollama pull qwen2.5vl:7b   # use the OLLAMA_MODEL of your preset
docker compose exec ollama ollama pull qwen2.5:7b   # and its OLLAMA_TRANSLATE_MODEL
```

### 4. Run the indexer

```bash
./reindex.sh
```

Or manually:

```bash
docker compose up indexer
```

The indexer will:
- Walk all subdirectories of `VIDEOS_PATH`
- Send each video to Whisper for transcription
- Save `.srt` files to a separate volume
- Index all speech segments in Meilisearch
- Extract frames every `TIMEBOX_INTERVAL` seconds
- Describe each frame with the vision model and index the visual descriptions

Track progress:

```bash
docker compose logs -f indexer
```

Already-indexed videos are skipped automatically on future runs.

### 5. Open the interface

```
http://localhost:8080
```

---

## Search modes

| Tab | What it searches |
|---|---|
| **Subtitles** | Spoken words — indexed from Whisper transcription |
| **Scenes** | Visual content — indexed from the frame descriptions |
| **Videos** | The library: every video with its technical data and filters |

---

## Features

| Feature | How to use |
|---|---|
| Search by speech | "Subtitles" tab — type any word |
| Search by scene | "Scenes" tab — describe what you see |
| Filter by collection | "Collection" selector |
| Watch exact moment | "▶ Watch" button on result |
| View full transcript | "≡ Subtitles" button on result |
| Download subtitle (.srt) | "↓ SRT" button |
| Download transcript (.txt) | "↓ TXT" button — speech only, no timestamps |
| Download video | "↓ Video" button |
| Import from YouTube, Instagram, TikTok… | "Downloader" tab — paste the links ([docs](docs/DOWNLOADER.md)); requires `docker compose up -d --build downloader web` |
| Choose conversion formats (H.264, H.265…) | Profile > Conversion profiles ([docs](docs/CONVERSION.md)) |

---

## New in the redesigned interface

Plan and stages: [.todo/REDESIGN.md](.todo/REDESIGN.md).

Upgrading from an earlier version: `docker compose build web indexer && docker compose up -d web indexer`.
The database only gains tables and columns. After the upgrade the worker creates a web copy of every video the
browser cannot open, which uses CPU and disk space.

| Feature | What it does |
|---|---|
| Technical data | Container, video, **every** audio track and embedded subtitles of each file, read automatically (`GET /api/video/tech`) |
| New layout | Side menu and top bar on every screen; themes Core, Data Hub, Lineage, Staging, Baseline (neutral gray), Validation (high contrast), Legacy and Dictionary, plus Automatic (follows the system); works on phones |
| Library | Menus **All**, **Videos**, **Audio** and **Images** (each shows only the filters that apply): filter by collection, tag, resolution (4K, Full HD, HD, vertical), number of audio tracks, status, codec and language, e.g. *which videos have 2 audio tracks* |
| Grid and technical table | Silent preview on hover; sortable table with resolution, codec, fps, bit rate, audio and size |
| Shareable filters | The page address keeps the filter (`/?tab=videos&resolution=fhd&audio=2`, `?tab=audios`, `?tab=imagens`, `?tab=todos`) |
| Library API | `GET /api/library`: filtering, sorting and pages on the server |
| Assistant everywhere | Chat bubble on every screen (Ctrl+J); the conversation follows you between screens, with a list of past conversations. Turn it off in your profile |
| Technical questions | The assistant reads the catalogue and technical data, e.g. *which videos have 2 audio tracks?*, lists **every** matching video below the answer (names come from the catalogue, not from the model), and links to the same filter in the Library. No "agent mode" switch to remember |
| **Convert** | A menu of its own for **video, audio and images**: pick an item, choose ready-made or **custom** profiles, order them, then preview and download. Video: container, codecs, resolution, fps, quality or bitrate, several audio tracks, subtitles (embedded or burned in, with style). **Batch**: convert up to 50 items at once, also from the archive lists. Audio (also extracted from a video): format, trim, fade, loudness. Image: format, size, quality and metadata, including removing the GPS location. The original never changes. Audio taken from a video becomes an item of the archive, listed in the Audio menu and on the video |
| **Audio page** | Same layout as the video page: large waveform and player on the left; transcript, details (source video, file facts, quality), files and comments on the right |
| **Web copy** | Files the browser cannot open (MPEG-2, H.265, MKV, AC-3 sound…) get an H.264 MP4 automatically; the original is untouched |
| **Choose what to watch** | A selector under the player switches between the original, its versions and conversions |
| **Image page** | Same layout: large view on the left, details and files on the right, organise under Manage |
| **Frame capture** | Pause a video and save that frame as PNG or JPG; it shows up in the Images menu, linked to the video and the moment |
| **Frame rate** | Each video is marked **constant** or **variable** frame rate (with the range), filterable in the archive; the converter keeps it or fixes it |
| Video page | Player with **captions**, timeline of speech, scenes and cuts (keyboard operable), transcript that follows playback, and a side panel with full technical data. A **Files** tab lists every version (4K, Full HD, HD…) to watch or download, plus subtitles, transcript, scene descriptions and audio export. Collection, thumbnail, tags and delete are under **Manage** |
| Comments | Notes tied to a moment of the video, shown on the timeline, with replies, resolve and *Cut from here* |
| Review status | Mark a video *In review*, *Needs changes* or *Approved*; filter the Library by it and ask the assistant *which videos need changes?* |
| Home | Videos to review, open comments and recently added videos on the first screen |
| One search | A search box on every screen for speech and scenes, with results grouped by video and each moment playable |
| Add files | Upload one or many videos, audio files and images at once, with options per type, progress, retry and cancel for each file; links and the network folder on the same screen (`/upload`) |
| Administration | For administrators, grouped as Library, AI and System |
| Queue | Its own menu; the admin chooses whether editors see the whole queue (on by default) or only their own submissions |
| Creative area per user | Allowed or blocked for each editor in **Admin > Users** |
| Images | Upload JPG, PNG, WebP or GIF: thumbnail, dimensions, camera data (date, camera, exposure, GPS), collection, tags, custom fields and rights, in their own **Images** menu |
| Audio files | Upload WAV, FLAC, MP3, M4A, AAC, OGG or Opus: technical data, transcription, search, player and a *Type* filter |
| Audio quality | Loudness (LUFS), true peak, silences, clipping, dead channel, inverted phase and waveform for every audio track, with a filter in the Library |
| Audio tracks | Download any track as WAV, FLAC, MP3, M4A or Opus, save it as a new item, or add/replace a track in a video without touching the original |
| Metadata and rights | Embedded ID3/BWF/iXML, role and language per track, author, ISRC, license and expiry, with filters for expired licenses |
| Audio editing | Trim, fade in/out and loudness normalisation (-23/-16/-14 LUFS), as a download or a new item |
| Who is speaking | Separates voices on the CPU and labels the transcript with the names you give |
| Quick settings | Gear icon with theme, language and the assistant bubble |
| Custom fields | The admin defines fields per collection (client, project, date…); they are searchable, filterable in the Library and known to the assistant. AI can suggest values, and a person checks them before saving |
| Accessibility | Keyboard focus, labels and contrast aimed at WCAG 2.1 AA |

---
## Updating the web interface

If `web/` code was changed, rebuild only the web container:

```bash
docker compose up -d --build web
```

Meilisearch and Whisper keep running. Indexed data is preserved.

---

## Deploy to a server (after indexing locally)

Videos are already on the server — you only need to transfer the index and subtitles.

### 1. Export volumes on local machine

```bash
docker run --rm -v ad-search_meili_data:/data -v $(pwd):/backup alpine \
  tar czf /backup/meili_data.tar.gz -C /data .

docker run --rm -v ad-search_srt_data:/data -v $(pwd):/backup alpine \
  tar czf /backup/srt_data.tar.gz -C /data .
```

### 2. Copy to server

```bash
scp meili_data.tar.gz srt_data.tar.gz user@server:/path/to/ad-search/
```

Also copy the project folder (`docker-compose.yml`, `web/`, `indexer/`) if not already there.

### 3. On the server: adjust `.env`

```env
VIDEOS_PATH=/real/path/to/videos/on/server
MEILI_MASTER_KEY=your-secret-key
```

### 4. On the server: import volumes

```bash
docker run --rm -v ad-search_meili_data:/data -v $(pwd):/backup alpine \
  tar xzf /backup/meili_data.tar.gz -C /data

docker run --rm -v ad-search_srt_data:/data -v $(pwd):/backup alpine \
  tar xzf /backup/srt_data.tar.gz -C /data
```

### 5. On the server: start web + Meilisearch only

Whisper and Ollama **do not need to run** on the server — transcription and scene analysis are already done.

```bash
docker compose up -d meilisearch web
```

### 6. Access

```
http://<server-ip>:8080
```

---

## Adding new videos

Copy the videos to the folder and run:

```bash
./reindex.sh
```

Only new files will be processed.

---

## Useful commands

```bash
# Check all container statuses
docker compose ps

# Stop everything
docker compose down

# Restart web only
docker compose restart web

# View web logs
docker compose logs -f web

# Monitor indexing progress
docker compose logs -f indexer
```

---

## Ports

| Service       | Port |
|--------------|------|
| Web interface | 8080 |
| Meilisearch   | 7700 |
| Whisper API   | 9000 |
| Ollama        | 11434 |

---

## Transcription time estimates

With `small` model on a J1800 (no GPU):

| Video duration | Estimated time |
|----------------|----------------|
| 30 seconds     | ~2–3 min       |
| 1 minute       | ~4–6 min       |
| 3 minutes      | ~12–18 min     |

For hundreds of short videos, let the indexer run overnight. It resumes from where it left off if interrupted.

---

## Whisper model options

Set `ASR_MODEL` in `.env` (the presets already choose one). On GPU, `ASR_QUANTIZATION=float16` halves VRAM compared to `float32`.

| Model    | Quality    | RAM usage | Speed                        |
|----------|------------|-----------|------------------------------|
| `tiny`   | basic      | ~400 MB   | fastest                      |
| `base`   | good       | ~600 MB   | fast                         |
| `small`  | great ✅   | ~1 GB     | moderate                     |
| `medium` | excellent  | ~2 GB     | slow on CPU, fast on GPU     |
| `large-v3` | best     | ~3–4.5 GB | GPU recommended              |

## Vision model options (scene descriptions)

Set `OLLAMA_MODEL` in `.env` (temperature via `OLLAMA_VISION_TEMPERATURE`, default `0.1`):

| Model                 | Status          | VRAM   | Notes |
|-----------------------|-----------------|--------|-------|
| `qwen2.5vl:7b`        | **default** ✅  | ~6 GB  | best in our test: accurate setting, little invention, ~1–2.5 s/frame (RTX 3060) |
| `minicpm-v`           | alternative     | ~5.5 GB| gets the setting right, but weaker Portuguese and invented details |
| `qwen2.5vl:3b`        | alternative     | ~3 GB  | for 8 GB GPUs: fast, but misses details and invents furniture/materials |
| `llava:7b` / `llava:13b` | not recommended | 5–9 GB | `llava:13b` hallucinated objects (office, bookshelf) in every test frame |
| `llama3.2-vision:11b` | untested        | ~8 GB  | does not load on Ollama 0.40.x (`mllama` architecture) |

Comparison details in [docs/GPU.md](docs/GPU.md#vision-model-comparison).

To list, switch, reprocess and clean up models, use `scripts/models.sh` (`status`, `list`,
`preset`, `set`, `reprocess-scenes`, `prune`) — see [docs/GPU.md](docs/GPU.md#managing-models-scriptsmodelssh).

---

## License

MIT License — free to use, modify and distribute.  
If you use or fork this project, please keep the original copyright notice.

© 2025 [Dante Basso](https://github.com/dcbasso) — see [LICENSE](LICENSE) for full terms.
