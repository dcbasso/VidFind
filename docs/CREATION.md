# Creating videos and ebooks

**Creative area** (side menu item; it opens inside the main screen, and `/create` leads there; **Videos**, **Images** and **Elements** are its submenus). A video project starts with a name (required) and, if you like, the idea, and follows a free flow: Idea, Elements, Scenes, Video and Book; nothing is required up front and everything can be adjusted later. The full plan is in `.todo/FEATURES.md` (sections 6 and 7).

## What already works

1. **Elements**: person, animal, vehicle, object, environment or other. Only the name is required; the
   more details on the sheet, the less the result varies.
   The element screen shows under **Used in** the video and image projects that use it (other people's
   projects not shared with you appear only as a count).
2. **Projects**: plot, output (video, ebook or both), aspect ratio, language, style and elements.
3. **Script**: the AI splits the plot into scenes using the sheets. Each scene can be edited, reordered,
   redone on its own and approved.

4. **Images** (optional, NVIDIA card): element options from the sheet (or from your own photo), text
   adjustments until it is right, approval, a reference sheet with several angles and one frame per scene using
   the approved images (up to 3 per scene).

5. **Ebook** (output "ebook" or "video and ebook"): the AI builds the outline and writes one chapter at a
   time, carrying the summary of the previous ones; you edit and approve. The cover and one illustration per
   chapter use the approved element images. Exports to **PDF** (A5), **EPUB** and **HTML** (single file).

6. **Video** (output "video"): each approved frame can be **animated** (optional), and the **Build video**
   button joins the scenes into an MP4, with narration and subtitles.

7. **Audiobook** (output "ebook"): the chapters with text become a narrated M4B or MP3, with chapter marks.

## Image projects

In the Creative area, **Images** opens image-only projects, with no need for a video or an element.

1. Give it a name and save. Describe the image, choose the **aspect ratio** (1:1, 16:9, 9:16, 4:5, 3:2, 2:3),
   the **size** (small, medium, large) and how many options (up to 4). You can also upload a photo or use a
   frame from a video in the archive.
2. **Adjust** asks for a change in text on an image. Nothing is overwritten: the history keeps them all,
   telling which one each came from, and you can mark several as favorites.
3. **Upscale** (2×, 3× or 4×, up to 7680 px on the longer side): choose photo or drawing and the method.
   Redoing always starts from the original image. Lanczos works on any server; the AI methods need the
   `upscaler` service (`./scripts/install.sh --upscaling`, see `docs/UPSCALING.md`). If you already had the
   service you must rebuild it (`docker compose up -d --build upscaler`), otherwise the screen shows
   "update the service".
4. **Use in element** copies the image to an element (new or existing) as an approved reference.
5. **Download** as PNG, JPG or WebP. In PNG and JPG, what was made with AI carries that information in the
   metadata (WebP does not).

**Elements in the image:** in the project, check up to 3 elements with an approved reference; new images come
out with them looking the same. **Adjust** still starts only from the chosen image.

Generating and adjusting require the `imagegen` service (below); uploading, upscaling, downloading and using in
an element do not.
The large sizes were not measured on an RTX 3060: if memory runs out, generate at medium and upscale.

API: `POST /api/create/projects` `{name, kind:"images"}`, `GET /api/create/projects?kind=images`,
`POST .../projects/<id>/images` `{target:"image", instruction, ratio?, size?, count?, source_id?}`,
`GET /api/create/images/upscalers`, `POST /api/create/images/<id>/upscale` `{factor, content?, engine?}`,
`POST /api/create/images/<id>/use` `{element_id}` or `{name, kind}`.

## Video

Steps on screen: approve a frame in each scene → (optional) **Animate scene** and approve the clip → **Build video**.

- **Trim**: in each scene, "Animation: from second X to Y" picks the part of the animated clip that goes in; if
  there is time left in the scene, the last frame stays still. Useful to cut a defect at the start or end.
- **References**: in a scene with more than 3 elements, check which ones (up to 3) go as images; the others come
  in only through the description.
- A scene with no animated clip goes in as the approved frame, with a slow zoom. You can build the whole video
  without animating anything, and even without a video card at this step (ffmpeg only).
- **Narration** reads the lines of each scene. The scene lasts what was set in the script or the speech length,
  whichever is longer. One voice per video (no per-character voice and no lip sync).
- **Subtitles** (optional) are burned into the picture with the text of the lines.
- **Transition**: hard cut or fade (darkens for 0.4 s between scenes).
- **Music** (optional): upload an MP3, M4A, OGG, WAV or FLAC up to 20 MB. It repeats until the end, plays low,
  goes lower during speech and fades out in the last 2 s. The app does not generate music: use only what you
  have the right to use.
- Output: 1280×720 (16:9), 720×1280 (9:16) or 960×960 (1:1), 24 fps, H.264 + AAC. The animated clip is generated
  smaller (832×480 at 16:9) and upscaled during assembly.
- Voices: Portuguese `pf_dora`, `pm_alex`, `pm_santa`; English `af_heart`, `am_adam`; Spanish `ef_dora`,
  `em_alex`, `em_santa`.

Animation (Wan 2.2 5B, Apache 2.0), measured on an RTX 3060 12 GB at 832×480, 24 fps:

| Clip | Time | Note |
|---|---|---|
| 2 s | ~2.5 min | |
| 3 s | ~3.5 min | |
| 5 s (maximum) | ~6.5 min | first generation, including model loading |

During generation the card is practically full (11.8 GB of VRAM) and the machine with 12 GB of RAM used 10 GB plus
3 GB of swap. The movement does not always follow the request (we asked for the dog to look at its owner and it was
the man who moved): generate again if needed. In the trial, the man, the dog and the car stayed as in the frame. A
detail that did not exist showed up in a corner of one of the clips: watch it before approving.

Enable narration (runs on CPU; image of about 1 GB):

```bash
./scripts/install.sh --tts
```

Or by hand: add `tts` to `COMPOSE_PROFILES` in `.env` and run `docker compose up -d --build`. Without the
service you can still build the video by unchecking narration.

Licenses: the voice model (Kokoro-82M) is Apache 2.0 and `kokoro-onnx` is MIT. Pronunciation uses `espeak-ng`
(GPL-3), installed inside the `tts` image: it matters to whoever redistributes that image, not to the generated
audio.

## Ebook

- **Audiobook**: needs the `tts` service (`./scripts/install.sh --tts`) and the admin must enable the `audiobook`
  format along with the others. One voice for the whole book; it speaks the title, the author and each chapter
  title. The approved cover goes inside the file. It runs in the queue, on CPU: while it narrates a long book,
  videos and images wait.
  API: `POST .../book/audiobook` `{format?: "m4b"|"mp3", voice?}`.
- In **Admin > Global settings**, the admin decides whether editors can create ebooks and which formats exist.
- The file includes the chapters that have text and only the **approved** illustrations. The last page states that
  the content was created with AI and which image models were used.
- Writing uses the chosen chat model. Tested with `qwen2.5:7b`: good as a draft, but review it
  (agreement errors and made-up details show up).
- The PDF fonts cover Portuguese, English and Spanish; other alphabets do not come out in the PDF (use EPUB/HTML).
- API: `POST /api/create/projects/<id>/book/outline` `{count?, instruction?, model_id?, replace?}`,
  `.../book/chapters/<cid>/write` `{words?, instruction?, model_id?}`,
  `GET .../book/export/{pdf,epub,html}`; enabling at `GET/PATCH /api/create/ebook`.

## Image generation

Needs an NVIDIA card with 12 GB (measured on an RTX 3060), 12 GB of RAM or more and about 65 GB of disk
(service image ~14 GB, models ~35 GB for images and ~18 GB for animation). Enable:

```bash
./scripts/install.sh --preset nvidia-12gb --imagegen
```

Or by hand: add `imagegen` to `COMPOSE_PROFILES` in `.env` and run:

```bash
docker compose up -d --build
docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b
```

Every model is optional after the first one: `flux2_klein_4b` (~12 GB) alone already creates and edits images;
`wan22_5b` is only needed to animate scenes. The service is ComfyUI, used only as an engine: it publishes no port
and the app builds the workflows.

| Model | License | Time per image (1024 px, RTX 3060) | Note |
|---|---|---|---|
| FLUX.2 Klein 4B (default) | Apache 2.0 | 9–38 s | creates and edits |
| Qwen-Image-Edit 2511 (GGUF Q4) | Apache 2.0 | 80–130 s | edits only; uses a lot of RAM (with 12 GB, it filled the swap) |

How it works:

- The request is translated into English by `OLLAMA_TRANSLATE_MODEL` before generating (in Portuguese, "Fusca"
  turned into a different car). If Ollama does not answer, the original text is sent.
- One image at a time, in the same worker as the videos: while a video is being processed, images wait.
- Files are kept in the database volume (`/data/create/<item>/`); deleting the item deletes the images.

Limits seen in the trial: adjustments may also change something that was not requested (beard color); in a scene
with several elements a detail may get lost (the print on clothing); with three people/objects already
referenced, the environment comes in only through the description.

## Installation

The script feature needs nothing new (images do: see above). Update and rebuild:

```bash
git pull && docker compose up -d --build web indexer
```

The script uses the same chat models as the assistant (**Admin > AI models**). With no model registered you can
still create elements, projects and scenes by hand.

## Who can use it

Only administrators, until one of them turns on **Allow editors to create videos and ebooks** in
**Admin > Global settings**.
Each person sees only what they created or what was shared with them (**can use**: view and duplicate;
**can edit**: also change). Whoever receives a project sees the elements attached to it.

## Versions

Every save that changes something creates a version, including the AI script. Restoring creates a new version.

## API

`GET /api/create/video/options`, `POST /api/create/projects/<id>/video` `{voice?, narration?, subtitles?, transition?, music?}`, the music at
`GET/POST/DELETE /api/create/projects/<id>/music` and, to
animate a scene, `POST /api/create/projects/<id>/images` with `{target: "clip", scene_id, instruction?}`.
The result appears in `GET .../images`; download it with `/api/create/images/<id>/file?download=1`.


`/api/create/elements` and `/api/create/projects` (CRUD, `duplicate`, `versions`, `restore/<v>`, `shares`),
`POST /api/create/projects/<id>/script` `{count?, instruction?, model_id?, replace_approved?}` and
`POST /api/create/projects/<id>/scenes/<sid>/rewrite` `{instruction?, model_id?}`.

## Using videos from the archive

No card or extra service needed: it uses the ffmpeg of `web` and `indexer`.

- **Archive frame** (element, scene or chapter): search by the video name or by what appears in the
  scene, pause the player at the moment and use the frame. It comes in as an image to approve, like an uploaded
  photo (up to Full HD).
- **Archive excerpt** (scene): mark start and end (0.5 to 60 s). The cut goes into the queue; once
  approved, it goes whole into the video, with the original sound (lower when there is narration). The edges are
  cropped to the project's aspect ratio.
- **Source**: each frame and excerpt stores the video and the instant, shown on the card with a link. What is
  generated from them and the assembled video carry the same reference. If the video is deleted, the name stays.
  The original is never changed.

## Queue, times and tokens

Generations appear in the **Jobs** panel and in Admin > Processing queue, together with the archive jobs.
Jobs, steps, generations and downloads show start, end, total time and tokens. There are tokens only where a
text model is called (translation, scene descriptions, translation of the image request); transcription,
ffmpeg and image generation use no tokens (`—`). Script, book and AI editing are under Admin >
AI metrics. What ran before this version has no tokens recorded.


## Continuing a scene

On a finished animation, **Continue from this scene** creates the next scene with its last frame already approved as the starting point (`POST /api/create/images/<id>/continue`). The animation stays approved, camera and elements are copied, and the previous scene's duration is reduced to the animation's, so the video does not freeze at the joint. Write what happens, tap **Animate scene**, repeat and, in the Video step, **build** everything. Each joint starts from an already generated frame, so in long sequences the look may drift; when that happens, generate a new frame for the scene.
