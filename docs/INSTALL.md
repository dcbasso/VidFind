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

## Área criativa (vídeos e ebooks)

Cadastros, roteiro, ebook (PDF, EPUB, HTML) e a montagem de vídeo já vêm com o `web` e o `indexer`. São opcionais:

- imagens e animação (NVIDIA 12 GB): `scripts/install.sh --imagegen`
- narração de vídeos e audiolivros (CPU): `scripts/install.sh --tts`

Ver [CREATION.md](CREATION.md).
