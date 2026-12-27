# Installing VidFind

## You need

- A Linux server or VM with [Docker Engine and Compose](https://docs.docker.com/engine/install/).
- A folder for the videos, with write permission.
- Optional: an NVIDIA card (8 GB of VRAM or more). Without it everything runs on the CPU, slower.

## With the script (recommended)

```bash
git clone https://github.com/dcbasso/VidFind.git && cd VidFind
sudo scripts/install-nvidia.sh      # only with an NVIDIA card
scripts/install.sh
```

It asks for the video folder and the administrator's e-mail and password, generates the secret keys, picks the hardware
preset from the card it finds, asks whether to turn on AI upscaling, starts the containers and pulls the models.

- `scripts/install.sh --check` only reports what was detected.
- Without questions: `VIDEOS_PATH=/videos ADMIN_EMAIL=you@example.com ADMIN_PASSWORD=... scripts/install.sh -y`.
- Running it again keeps your `.env` (a backup is written next to it).

## By hand

```bash
cp .env.example .env                  # fill in VIDEOS_PATH, both keys and the admin
cat presets/cpu.env >> .env           # or presets/nvidia-12gb.env, see docs/GPU.md
docker compose up -d --build
docker exec ad-search-ollama ollama pull qwen2.5vl:7b     # the models named in your preset
```

## After installing

1. Open `http://<server>:8080` and sign in.
2. Upload a video, or copy it into `_inbox/` and import it.
3. In **Admin > Global settings** check the GPU and the upscaling engines.

## AI upscaling (optional)

It runs in its own container, `upscaler`, with a large image (PyTorch). On NVIDIA, building it takes about 35 GB of
free disk (estimate); the install script stops if there is less. Turn it on or off at any time:

```bash
scripts/install.sh --upscaling
scripts/install.sh --no-upscaling
```

With an NVIDIA preset, two more engines can be added (details and licenses in [UPSCALING.md](UPSCALING.md)):

```bash
scripts/install.sh --rtx-vsr     # RTX Video Super Resolution (proprietary NVIDIA package)
scripts/install.sh --seedvr2     # SeedVR2 (best quality, slow, 12 GB of VRAM)
```

By hand: set `COMPOSE_PROFILES=upscaling` in `.env` and run `docker compose up -d --build`. See
[UPSCALING.md](UPSCALING.md).

## Updating

```bash
git pull && scripts/install.sh
```

## Technical data of each video

The indexer reads every original file with `ffprobe` (container, video, **all** audio tracks, embedded subtitles) and
stores the result. Nothing to enable: after an update it reads the existing archive on its own, without changing any
file, and the jobs panel shows the progress. Missing or unreadable files are listed in `docker compose logs indexer`
(lines with `Ficha técnica`). Query one video with `GET /api/video/tech?video_path=`.

## Library (Videos) in the new interface

Filters use the technical data above: collection, tag, resolution (4K, Full HD, HD, SD, vertical), audio tracks,
status and, under "More filters", codecs and languages. Videos whose file was not read yet, or cannot be read, stay
out of the technical filters and the screen says how many. Nothing to enable; the address of the page keeps the filter.

## Assistant in the new interface

Nothing new to install: it uses the models from Admin > AI models. Pick a model with tool support (the default
`qwen2.5:7b` has it) so it can answer technical questions from the catalogue; without tool support it falls back to
searching speech and scenes. The chat bubble is on by default and each person can turn it off in Profile. Answers are
generated on the server, so leaving the screen does not lose them; restarting the `web` container does.

## Video page in the new interface

Nothing to install. "Captions on video" turns the subtitles on in the player (the choice is remembered in the
browser) using `GET /api/subtitle?video_path=...&format=vtt`. The **Details** tab needs the technical data above;
while a file is still being read it says so.

The **Files** tab (also opened by the **Download** button next to **Manage**) lists the versions of the video, to watch
in the player or download, the subtitles, transcript and scene descriptions in the selected content language, and the
audio track export. **Manage** keeps only what changes the item. Nothing to install.

## Converter (new interface)

**Convert** in the menu (also the button in the **Files** tab of a video or audio file, and on an image page) makes new
files from an item in the archive, in three steps: pick the media type and the item, choose the outputs, follow the
conversion. The original never changes. Ready-made profiles or **Custom**, which can be saved as a personal profile.

- **Video**: MP4, MKV, MOV or WebM; H.264, H.265, AV1, VP9, ProRes or the original video untouched; resolution, fps,
  quality or bitrate; audio codec, bitrate, channels and sample rate; up to 8 audio tracks (from the original or from
  audio files already in the archive) with language and delay. At least one thing must differ from the original.
- **Audio** (from an audio file, or "Audio only" from a video): MP3, M4A, FLAC, WAV 16/24 bit or Opus; bitrate, channels,
  sample rate, track, start and end, fade in and out, loudness (-23, -16 or -14 LUFS).
- **Image**: JPEG, PNG, WebP, TIFF or AVIF; maximum size (never enlarges); quality; keep the metadata, remove the
  location, or remove everything. TIFF keeps only the basic camera data, without GPS. Animated images keep the first frame.
- **Subtitles** (video only): none, **embedded** as tracks you can turn on in players such as VLC, or **burned** into the
  picture (size, color, background, top or bottom). They come from the VidFind transcripts (every language) or from the
  subtitle streams already in the original. Image-based subtitles (DVD, Blu-ray) can only be kept, embedded in MKV.
  Burning re-encodes the video. To take subtitles out as a file, use the **Files** tab.
- **Batch**: up to 50 items of the same type. Pick them with **Select several** in step 1, or mark them in the archive
  lists and press **Convert**. The outputs are chosen once; what does not fit an item (for instance, burning subtitles
  on a video without any) is skipped and the screen says why before you start. The batch page shows the overall
  progress, downloads the ready files and cancels the rest. Outside audio tracks are not available in a batch.
- **Audio taken from videos** becomes an item of the archive, one per track or clip, listed in the **Audio** menu and in
  the **Audio** tab of the video. It is not transcribed again: its page shows the speech of the source video, so search
  does not return each line twice. Its page has the waveform, quality, source video, details and one file per format.
  Deleting the item removes those formats; deleting the video keeps the item. Audio extracted before the update becomes
  items by itself, created by the `indexer` within a minute or so.
- **Capture frame** (button under the player, or the **Frames** tab of a video): saves the frame at that moment as PNG or
  JPG in the archive, linked to the video and the time. It appears in the **Images** menu. If the browser cannot play the
  file, type the time.
- **Web copy**: when the browser cannot open a video (MPEG-2, H.265, MKV, AC-3 sound, 10-bit H.264…), the worker makes
  an H.264 MP4 by itself, for new files and, after an upgrade, for the ones already in the archive. It runs in the queue
  with low priority and uses disk space in `.converted/`; with a large archive of such files, expect it to take a while.
  The original is never changed. Delete the copy under **Files** if you do not want it (it is not made again unless you
  ask with **Create web copy**). Under the player, **Watching** switches between the original, versions and conversions.
- **Frame rate**: the technical sheet says whether a video is **constant** or **variable** (with the range), and the
  archive can filter by it. In **Custom**, "Same as original" keeps a constant source constant and a variable one
  variable; "Constant, same rate" or a number fixes it. Editors such as Kdenlive ask to transcode variable files.
  Existing videos are measured in the background by the `indexer` after the update.
- **Sorting** in the All, Video, Audio and Images menus is remembered per menu, in the browser and in the account.
- Video and audio run on the `indexer` worker, on the same queue as everything else (H.264/H.265 use the NVIDIA card
  when conversion by GPU is enabled). Images are converted at once by the `web` container.
- Files go to `VIDEOS_PATH/.converted/<item id>/` (hidden folder, not indexed). Deleting the item deletes them too.
- Limits: video upscaling here uses Lanczos, without AI; size estimates are rough;
  AV1, VP9 and ProRes are encoded on the CPU and can take much longer than the video.
- Update with `docker compose build web indexer && docker compose up -d web indexer`.

## Comments and review status (new interface)

Nothing to install: two new tables (`video_comments`, `video_reviews`) are created when the web container starts.
As with any update, copy `vidfind.db` first. On the video page, the **Comments** tab keeps notes tied to a moment of
the video (with replies, resolve and "Cut from here"), and **Review** marks the video as *In review*, *Needs
changes* or *Approved*. The Library filters by that status. Only signed-in users can see or write comments; only the
author or an admin deletes one. The current interface (port 8080) does not show them, and deleting a video there
removes its comments too.

## Home and search (new interface)

Nothing to install. **Home** is the first screen: videos waiting for review, open comments, recently added videos and
the system totals. The search box at the top is on every screen (`/` focuses it). Results are grouped by video, and
"Search in" limits them to speech or scenes (the old `?tab=legendas` and `?tab=cenas` addresses still work).

## Adding files (new interface)

**Add** in the menu has three tabs: upload a file, paste links (needs the `downloader` service, see
[DOWNLOADER.md](DOWNLOADER.md)) and import from the network folder (files copied to the inbox folder by Samba). The
old addresses `/?tab=downloader` and `/admin#inbox` lead there.

**Upload files** takes one or many videos, audio files and images at once, in any mix. Videos and audio join the
processing queue as each one finishes uploading, with the options chosen for their type; images are added right away.
A file that fails does not stop the others and can be retried; cancelling removes the partial file from the server.
Keep the tab open until the batch ends: after closing it, pick the missing files again. Dropping a folder is not
supported. Each library menu has its own upload button (`/upload?kind=video|audio|image`). Nothing to install.

## Custom fields (new interface)

Nothing to install: two new tables (`custom_fields`, `video_field_values`) are created when the web container starts.
Copy `vidfind.db` first. In **Admin > Fields**, create a field (text, number, date, choice list or yes/no) for one
collection or for all. Fill it under **Details** on the video page. Values are found by the search box and the Library
text filter; choice and yes/no fields also become a Library filter. **Suggest with AI** needs a model in Admin > AI
models and a video with transcript or scenes; nothing is stored until a person saves. Deleting a field deletes its
values.

## Themes (new interface)

Pick a theme under the gear button at the top (Quick settings, together with language and the assistant bubble); the choice (like the language) is saved to your account, so it follows you on any device: Core, Data Hub, Lineage, Staging, Baseline
(colorless gray for judging video colors), Validation (high contrast), Legacy, Dictionary, or Automatic (Staging
or Core, following the system). To set the default for new visitors, change `theme` in `web/config.json`. It
takes the internal id, not the name on screen: `auto`, `grafite` (Core), `lago` (Data Hub), `ameixa` (Lineage),
`claro` (Staging), `estudio` (Baseline), `contraste` (Validation), `sepia` (Legacy), `papel` (Dictionary).
Nothing to install.

## Who sees the queue and the creative area (new interface)

The queue has its own menu entry, **Processing queue**; **Admin** appears only for administrators (editors reach their API keys from
**Profile**). Nothing to install.

- **Queue for editors** — on by default. **Admin > Global Settings > Processing queue** turns it off: the menu entry is
  hidden and each editor only follows their own submissions.
- **Creative area per person** — **Admin > Users**, column *Creative area*: *Default*, *Allowed* or *Blocked*. *Default*
  follows the switch in **Admin > Global Settings**. Administrators are always allowed.

Both rules apply to the new interface only; the old one on port 8080 does not enforce them.

## Audio files (new interface)

**Add > Upload** (and the network folder) also accept WAV, FLAC, MP3, M4A, AAC, OGG and Opus. An audio file gets its
technical data and a transcription, shows up in search and in **Videos** (filter *Type*), and has collections, tags,
custom fields, comments and review status like a video. It can be converted to other audio formats (see Converter); there is no scene description or cutting. Nothing to
install. An audio file with the same name as a video in the same collection is renamed, so their subtitles stay apart.

### Audio quality

The worker measures every audio track (audio files and videos, including the ones already in the library) in the
background, on the CPU: integrated loudness and loudness range (EBU R128), true peak, silences, clipping, dead channel,
inverted phase and the waveform. The result shows on the item page (**Details**, and a waveform row on the timeline)
and as the *Audio quality* filter in **Videos**. Nothing to install: it uses the ffmpeg already in the worker, so it
needs the `indexer` to be updated (`docker compose build indexer && docker compose up -d --no-deps indexer`). On a large
library the first pass takes a while.

### Extract, convert and replace audio tracks

On the item page, the **Files** tab can convert any audio track to WAV (16 or 24 bit), FLAC, MP3, M4A or Opus (it goes
through the queue, and the file is downloaded from the converter), or save it as a new library item. On videos, **Manage** can also add or replace a track with an audio from the library, creating a new video
(the picture is copied, not re-encoded). Originals are never changed. *Save to library* and track replacement run in the
`web` container; conversion for download runs in the `indexer`.

### Metadata, track roles and rights

**Details** on the item page shows the tags embedded in the file (ID3, BWF, iXML; the file is never rewritten), lets you
record the role and language of each audio track, and the rights (author, holder, ISRC, licence, expiry, permitted use).
**Videos** filters by licence state (expired, expiring within 30 days) and track role. Nothing to install.

### Trim, fade, normalise and who is speaking

Under **Files > Trim and adjust**, the audio conversion and *save to library* accept a start and end, fade in/out and loudness normalisation
(-23, -16 or -14 LUFS, two-pass). In **Details > Who is speaking**, the worker separates the voices of the first track
and labels the transcript; you name each person. It uses the transcript lines, runs on the CPU with sherpa-onnx and downloads one
voice model (about 30 MB, 3D-Speaker CAM++, Apache 2.0) on first use into the database volume, so the worker needs
internet that first time. Update the `indexer` image to get it (`docker compose build indexer && docker compose up -d
--no-deps indexer`).

## Images (new interface)

Nothing to configure: rebuild the `web` container. Upload JPG, PNG, WebP or GIF on the **Add** screen (or through the network folder). Images skip the processing queue and show up right away under **Images**, with thumbnail, dimensions, the data the camera recorded (date, camera, exposure, GPS), collection, tags, custom fields and rights. SVG, HEIC, TIFF and RAW are not accepted. A file whose content does not match its extension is refused.

Not included yet: finding faces or objects in images, searching by what the picture shows, and comments on images.

## Testing the new interface side by side (temporary)

While the redesign is on `redesign-dec-2026`, a second `web` container can serve it on port 8090 while 8080 keeps
the current screens. Database, videos, search, queue and GPU are **shared**: anything uploaded, edited or deleted on
8090 also changes on 8080. From the installation folder:

```bash
git fetch && git worktree add --detach ../vidfind-next origin/redesign-dec-2026
# .env: append ":../vidfind-next/docker-compose.next.yml" to COMPOSE_FILE
#       (create COMPOSE_FILE=docker-compose.yml:... if absent) and add NEXT_SOURCE=../vidfind-next
docker compose build web-next && docker compose up -d --no-deps web-next
```

To update it: `git -C ../vidfind-next fetch && git -C ../vidfind-next checkout --detach origin/redesign-dec-2026`, then
run the last command again. Do not rebuild `web` from a folder that already has the new screens.
The worker is **not** duplicated. Features that need it (audio quality, and later audio steps) require building the
`indexer` from the new code too: `docker-compose.next.yml` points its build at the same folder, so run
`docker compose build indexer && docker compose up -d --no-deps indexer`. To go back, remove the `indexer` block from
that file (or the two `.env` lines) and build the indexer again.

To remove it: `docker compose rm -sf web-next`, then undo the two `.env` lines.

## Área criativa (vídeos e ebooks)

Cadastros, roteiro, ebook (PDF, EPUB, HTML) e a montagem de vídeo já vêm com o `web` e o `indexer`. São opcionais:

- imagens e animação (NVIDIA 12 GB): `scripts/install.sh --imagegen`
- narração de vídeos e audiolivros (CPU): `scripts/install.sh --tts`

Ver [CREATION.md](CREATION.md).
