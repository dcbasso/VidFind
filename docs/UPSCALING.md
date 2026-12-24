# Upscaling

Upscaling makes a video larger than the original. It is always an explicit choice: conversion profiles never enlarge a
video, and the original file is never changed.

## Where it is

- **Video page > Cuts tab**: pick "Upscale to" (1080p, 1440p or 4K, measured on the shorter side). It applies to a
  manual cut, to an AI suggested cut, or to the whole video ("Upscale the whole video").
- **Admin > Global settings**: the state of every engine, the default engine and which ones are turned on.

## Engines

| Engine | For | CPU | NVIDIA VRAM | Status |
|---|---|---|---|---|
| Lanczos (FFmpeg) | any video, fast; adds no detail | yes | not used | available |
| Real-ESRGAN | real footage | yes, very slow | 4 GB | planned |
| Real-ESRGAN Anime | drawings and animation | yes, slow | 4 GB | planned |
| Real-CUGAN | drawings and animation | yes, slow | 4 GB | planned |
| SeedVR2 | best quality, real footage | no | 12 GB | planned |
| FlashVSR | real footage, faster than SeedVR2 | no | 12 GB | planned |
| RTX Video Super Resolution | very fast, real footage | no | 6 GB | planned, SDK license to check |

The VRAM figures of planned engines are estimates, not measured here.

An engine the server cannot run is still listed, disabled, with the reason. The worker detects the card with
`nvidia-smi` when it starts; after changing the hardware, restart the `indexer`. See [GPU.md](GPU.md).

## Automatic (the default)

1. The admin's default engine, when it is available and fits the video type.
2. Otherwise the best available one: AI is only picked on its own when there is an NVIDIA card, and the heavy
   engines (SeedVR2, FlashVSR) are never picked automatically.
3. Lanczos when nothing else applies.

Today Lanczos is the only engine that runs, so automatic always means Lanczos, with or without a card. It runs on the
CPU, and the result is encoded with x264.

## Adding an engine

Add or update the entry in `shared/upscaling.py` (`ENGINES`), run it in the worker (`run_edit_step`), set
`implemented` to `True` and add the `up.e.<id>` texts in `web/static/i18n.js` (pt, en, es).
