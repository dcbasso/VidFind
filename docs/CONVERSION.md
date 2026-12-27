# Conversion profiles

A profile says how to generate a version of a video. In the Downloader, in Upload and in the Samba import, the user
picks as many as they want (up to 10): **each profile becomes a queue item and produces one file**. The original in
`RAW/` is never changed.

Each user creates their own in **Profile > Conversion profiles** and only sees those. The system profiles (Web 720p,
Web 1080p, Web 4K and H.265 1080p) are available to everyone and can be copied, but not changed.

| Setting | Values |
|---|---|
| Codec | H.264, H.265 |
| Resolution | same as original, up to 2160p, 1440p, 1080p, 720p or 480p (height; never upscales) |
| Quality | high, balanced, economy, or CRF from 16 to 34 |
| Speed | fast, medium, slow |
| Frames per second | same as original, up to 30, up to 60 |
| Audio | AAC from 96 to 320 kbps |

## Rules

- Only what was picked is generated. With no profile, you keep just the original.
- The job stores a copy of the settings: editing or deleting the profile does not change what is already queued.
- Two profiles that would produce the same file (for example, 1080p and 4K of a 720p video) produce only one.
- If a conversion fails, the others and the indexing carry on. "Reprocess" redoes only what failed.
- **Player:** uses the H.264 version up to 1080p. Without one, it uses the original. H.265 does not play in every
  browser, so it is never chosen for the player; the screen warns you when there is no H.264 version.
- The player file does not change after the first indexing, because the index identifies the video by it.

## CPU or GPU

Each profile has a **Processor**: Automatic (default), CPU or GPU. The admin sets what "Automatic" does in
**Admin > Global settings > Video conversion**:

| Policy | Automatic uses |
|---|---|
| Recommended (default) | GPU for H.265, CPU for H.264 |
| Fastest | GPU whenever possible |
| Smallest files | CPU |

A profile that asks for CPU or GPU overrides the policy. The **Do not use the GPU for any conversion** checkbox overrides
everything, to leave the card free for AI. The GPU is only used if the test run when the `indexer` starts succeeded;
without it, or if it fails on a video, the conversion runs on the CPU. Existing installations stay on CPU until the admin
changes it.

Each conversion records where it ran, how long it took and the size (Admin queue and the video download menu). See
[GPU.md](GPU.md).

## Creating a profile

In **Profile > Conversion profiles**, "What is this video for?" fills in codec, resolution and quality: watching in the
browser, on a phone, storing in little space or delivering in 4K. "Store in little space" asks for the CPU, which
produces the smallest file. Any manual change turns it into "Custom".

## Files

The system H.264 profiles use the usual folders (`720p/`, `1080p/`, `4k/`). The others go to `CONVERTED/<folder>/`.
Every version shows up in the video download menu.

## API

`GET/POST /api/conversion-profiles`, `PATCH/DELETE /api/conversion-profiles/<id>`, `POST /<id>/duplicate`.
`POST /api/jobs`, `/api/inbox/import` and `/api/downloads` accept `profile_ids: [1, 4]`. Without this field, the old
`resolutions` behavior applies, which guarantees a web version.

## One-off settings

**Adjust output…** (upload, downloads, import and the Cuts tab) opens the same fields as a profile. Use them once or save
them as a profile. In the API, `profile_ids` accepts ids or `{name, spec}` objects; edit plans accept an `output` object.
