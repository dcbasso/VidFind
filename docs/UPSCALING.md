# Upscaling

Upscaling makes a video larger than the original. It is always an explicit choice: conversion profiles never enlarge a
video, and the original file is never changed.

## Where it is

- **Adjust output…** (same tab): codec (H.264/H.265), quality or CRF, speed, fps, AAC bitrate and CPU/GPU, for this
  cut or saved as a conversion profile. Without it: H.264, high quality and 256 kbps audio when upscaling.
- **Video page > Cuts tab**: pick "Upscale to" (FHD 1080p, 2K 1440p, 4K 2160p or 8K 4320p, measured on the shorter side). It applies to a
  manual cut, to an AI suggested cut, or to the whole video ("Upscale the whole video").
- **Admin > Global settings**: the state of every engine, the default engine and which ones are turned on.

**8K:** the AI models enlarge up to 4x, and Lanczos covers the rest (from 480p, 8K adds little over 4K). The output is
H.264, which most browsers cannot play at 8K: download it. SeedVR2 at 4K/8K is likely to run out of memory on 12 GB.

## Engines

| Engine | For | CPU | NVIDIA VRAM | Runs in | Status |
|---|---|---|---|---|---|
| Lanczos (FFmpeg) | any video, fast; adds no detail | yes | not used | `indexer` | available |
| Real-ESRGAN | real footage | yes, very slow | 4 GB | `upscaler` | available |
| Real-ESRGAN Anime | drawings and animation | yes, slow | 4 GB | `upscaler` | available |
| Real-CUGAN | drawings and animation | yes, slow | 4 GB | `upscaler` | available |
| SeedVR2 | best quality, real footage, very slow | no | 12 GB | `upscaler` (optional) | available |
| RTX Video Super Resolution | very fast, real footage | no | 6 GB | `upscaler` (optional) | available |
| FlashVSR | real footage, faster than SeedVR2 | no | 12 GB | | not included |

The VRAM figures are estimates, not measured here.

An engine the server cannot run is still listed, disabled, with the reason: no NVIDIA card, not enough VRAM, not
installed, turned off by the admin or coming soon.

## Turning the AI engines on

```bash
scripts/install.sh --upscaling
```

This starts the `upscaler` container (see [INSTALL.md](INSTALL.md)). With the NVIDIA overlay it uses the card. It sees
the card itself, so no extra setting is needed. It is only reachable inside the compose network, and it only reads and
writes intermediate files under `VIDEOS_PATH/.edits`.

Models are downloaded on first use into the `upscale_models` volume, from the official releases:

| Model | Source | License |
|---|---|---|
| `realesr-general-x4v3`, `realesr-animevideov3` | [xinntao/Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | BSD-3-Clause (repository) |
| `up2x-latest-conservative` | [bilibili/ailab](https://github.com/bilibili/ailab/tree/main/Real-CUGAN) | MIT |

The projects publish no checksums, so only the download size is verified.

Real-ESRGAN and Real-CUGAN are loaded with [spandrel](https://github.com/chaiNNer-org/spandrel). They work frame by frame: check for
flicker and artificial-looking faces before using the result.

## RTX Video Super Resolution and SeedVR2

Both need the NVIDIA overlay and are added to the `upscaler` image only when asked:

```bash
scripts/install.sh --rtx-vsr     # sets UPSCALE_RTX_VSR=1
scripts/install.sh --seedvr2     # sets UPSCALE_SEEDVR2=1
```

- **RTX Video Super Resolution** uses NVIDIA's [`nvidia-vfx`](https://pypi.org/project/nvidia-vfx/) package (0.2.1.0).
  It is **proprietary**, not covered by VidFind's MIT license: read NVIDIA's terms before turning it on. It needs a
  Turing card or newer and Linux driver 570.190+. It scales up to 4x. It also needs the driver's `libnvidia-ngx`, which
  headless server drivers leave out: on Ubuntu install the matching `libnvidia-gl-<driver>` package (for example
  `libnvidia-gl-620-server`) and run `docker compose up -d --force-recreate upscaler`. Without the library the engine
  shows as not installed.
- **SeedVR2** comes from [numz/ComfyUI-SeedVR2_VideoUpscaler](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler)
  v2.5.23 (Apache-2.0, pinned by commit; its authors no longer maintain it). The model (3B, several GB) is downloaded
  on first use. The default settings aim at 12 GB cards; on larger cards, or if it runs out of memory, replace them with
  `UPSCALE_SEEDVR2_ARGS` in `.env` (arguments of its `inference_cli.py`).

**FlashVSR is not included**: it needs an attention extension compiled for the card, and third-party guides report far
more VRAM than 12 GB (not verified here).

## How an AI upscale runs

1. The indexer cuts (and crops, for 9:16) at the original size.
2. The `upscaler` enlarges it: Real-ESRGAN and Real-CUGAN frame by frame in tiles (smaller tiles if the card runs out of
   memory), RTX Video Super Resolution whole frames, SeedVR2 in blocks of frames.
3. The indexer brings it to the exact size, sharpens and burns the subtitles.

Intermediate files are removed, but they need free disk space while the job runs. The card is shared with Whisper and
Ollama: keep **max concurrent jobs** at 1.

## Automatic (the default)

1. The admin's default engine, when it is available and fits the video type.
2. Otherwise the best available one: AI is only picked on its own when there is an NVIDIA card (for footage, RTX Video
   Super Resolution if installed, else Real-ESRGAN; for drawings, Real-ESRGAN Anime). SeedVR2 only runs when chosen.
3. Lanczos when nothing else applies.

## Adding an engine

Add or update the entry in `shared/upscaling.py` (`ENGINES`), add its model to `upscaler/upscaler.py` (`MODELS`), set
`implemented` to `True` and add the `up.e.<id>` texts in `web/static/i18n.js` (pt, en, es).
