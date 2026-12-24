# Upscaling

Upscaling makes a video larger than the original. It is always an explicit choice: conversion profiles never enlarge a
video, and the original file is never changed.

## Where it is

- **Video page > Cuts tab**: pick "Upscale to" (1080p, 1440p or 4K, measured on the shorter side). It applies to a
  manual cut, to an AI suggested cut, or to the whole video ("Upscale the whole video").
- **Admin > Global settings**: the state of every engine, the default engine and which ones are turned on.

## Engines

| Engine | For | CPU | NVIDIA VRAM | Runs in | Status |
|---|---|---|---|---|---|
| Lanczos (FFmpeg) | any video, fast; adds no detail | yes | not used | `indexer` | available |
| Real-ESRGAN | real footage | yes, very slow | 4 GB | `upscaler` | available |
| Real-ESRGAN Anime | drawings and animation | yes, slow | 4 GB | `upscaler` | available |
| Real-CUGAN | drawings and animation | yes, slow | 4 GB | `upscaler` | available |
| SeedVR2 | best quality, real footage | no | 12 GB | | planned |
| FlashVSR | real footage, faster than SeedVR2 | no | 12 GB | | planned |
| RTX Video Super Resolution | very fast, real footage | no | 6 GB | | planned, SDK license to check |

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

They are loaded with [spandrel](https://github.com/chaiNNer-org/spandrel). The model works frame by frame: check for
flicker and artificial-looking faces before using the result.

## How an AI upscale runs

1. The indexer cuts (and crops, for 9:16) at the original size.
2. The `upscaler` enlarges every frame, in tiles; if the card runs out of memory it retries with smaller tiles.
3. The indexer brings it to the exact size, sharpens and burns the subtitles.

Intermediate files are removed, but they need free disk space while the job runs. The card is shared with Whisper and
Ollama: keep **max concurrent jobs** at 1.

## Automatic (the default)

1. The admin's default engine, when it is available and fits the video type.
2. Otherwise the best available one: AI is only picked on its own when there is an NVIDIA card (Real-ESRGAN for
   footage, Real-ESRGAN Anime for drawings).
3. Lanczos when nothing else applies.

## Adding an engine

Add or update the entry in `shared/upscaling.py` (`ENGINES`), add its model to `upscaler/upscaler.py` (`MODELS`), set
`implemented` to `True` and add the `up.e.<id>` texts in `web/static/i18n.js` (pt, en, es).
