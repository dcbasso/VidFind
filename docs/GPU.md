# Running VidFind with an NVIDIA GPU

VidFind runs on CPU out of the box. With an NVIDIA GPU, Whisper (transcription) and Ollama (scene description and translation) run on CUDA. That is an order of magnitude faster, and it makes larger models and shorter scene intervals practical.

Only the Docker layer changes. The VidFind code (`indexer`, `web`) is identical in both profiles.

## How it is organized

| File | Role |
|---|---|
| `docker-compose.yml` | Base stack. Runs anywhere (CPU). |
| `docker-compose.gpu.yml` | NVIDIA overlay: reserves the GPU for `whisper-worker`, `ollama` and video conversion (`indexer`) and uses the CUDA Whisper image. |
| `presets/*.env` | Model choices per hardware profile, appended to your `.env`. |

The preset sets `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml`, so a plain `docker compose up -d` picks up the overlay. You don't need `-f` flags.

## Pick a preset

| Preset | Whisper | Scenes (Ollama) | Translation | Scene interval | Status |
|---|---|---|---|---|---|
| `cpu.env` | `small` | `moondream` | `qwen2.5:3b` | 10s | — |
| `nvidia-8gb.env` | `medium` int8 | `qwen2.5vl:3b` | `qwen2.5:3b` | 5s | estimated |
| `nvidia-12gb.env` | `medium` float16 | `qwen2.5vl:7b` | `qwen2.5:7b` | 5s | **validated** (RTX 3060 12GB) |
| `nvidia-16gb.env` | `large-v3` int8 | `qwen2.5vl:7b` | `qwen2.5:7b` | 3s | estimated |
| `nvidia-24gb.env` | `large-v3` float16 | `qwen2.5vl:7b` | `qwen2.5:7b` (both loaded) | 2s | estimated |

The rule behind the presets: **every model must fit entirely in VRAM.** If Ollama spills part of a model into system RAM, inference slows down 5–10×. Whisper keeps its model loaded, so the Ollama budget is *VRAM minus Whisper*. `OLLAMA_MAX_LOADED_MODELS=1` with a short `OLLAMA_KEEP_ALIVE` makes the vision and translation models take turns instead of competing for memory.

Measured on an RTX 3060 12GB: Whisper `medium` float16 uses about 2.1 GB.

## Host requirements

On Debian 12/13 or Ubuntu 22.04+ (amd64), the script does steps 1 and 3 below and adds the NVENC library:

```bash
scripts/install-nvidia.sh --check   # only reports what is missing
sudo scripts/install-nvidia.sh      # installs it, asking before each step
```

Run it on the machine that has the GPU and Docker. With GPU passthrough that is the VM, not the Proxmox host.
It never replaces a working driver, and stops if apt wants to upgrade or remove packages to add the NVENC library.
A new driver needs a reboot; run the script again afterwards. Setting up the Container Toolkit restarts Docker and its
containers. On Debian it enables the `contrib` and `non-free` apt components, keeping a backup. It does not install Docker.

Tested on Ubuntu 24.04 with a driver already present. The driver installation from scratch and Debian are not tested yet.

To do it by hand:

1. **NVIDIA driver.** On Ubuntu, use the server/compute variant:
   ```bash
   sudo ubuntu-drivers list --gpgpu
   sudo ubuntu-drivers install --gpgpu nvidia:<version>-server-open   # "-open" for Turing (RTX 20xx) and newer
   sudo apt install -y nvidia-utils-<version>-server
   sudo reboot
   nvidia-smi
   ```
2. **Docker Engine** from Docker's apt repository (not the snap package, which doesn't work well with the NVIDIA toolkit).
3. **NVIDIA Container Toolkit**:
   ```bash
   sudo apt install -y nvidia-container-toolkit     # after adding NVIDIA's apt repository
   sudo nvidia-ctk runtime configure --runtime=docker
   sudo systemctl restart docker
   docker run --rm --gpus all ubuntu nvidia-smi     # must print your GPU
   ```

### Running in a VM (Proxmox, etc.)

Pass the whole GPU through to the VM:
- **Host:** IOMMU enabled; bind the GPU and its audio function to `vfio-pci` (`options vfio-pci ids=<vendor:device>,<vendor:device>`); blacklist `nouveau`.
- **VM:** machine `q35`, UEFI (OVMF) with Secure Boot off (so the NVIDIA kernel module loads without signing), ballooning disabled (`balloon=0`, required with PCI passthrough), `hostpci0: <bus>,pcie=1`, and **no** "Primary GPU" (keep the virtual display so the console keeps working).
- A passed-through GPU belongs to a single VM at a time.

## Deploy

```bash
git clone https://github.com/dcbasso/VidFind.git && cd VidFind
cp .env.example .env                 # fill in VIDEOS_PATH, keys and admin
cat presets/nvidia-12gb.env >> .env  # or the preset for your GPU
docker compose up -d --build

# pull the models named in the preset
docker exec ad-search-ollama ollama pull qwen2.5vl:7b
docker exec ad-search-ollama ollama pull qwen2.5:7b
```

## Verify the GPU is used

```bash
# both should show "Driver":"nvidia"
docker inspect ad-search-whisper ad-search-ollama --format '{{.Name}}: {{json .HostConfig.DeviceRequests}}'

# Whisper: expect "device cuda, quantization float16"
docker compose logs whisper-worker | grep -i quantization

# Ollama: PROCESSOR column must read "100% GPU" while a model is loaded
docker exec ad-search-ollama ollama ps

# live view while a video is processed
watch -n1 nvidia-smi
```

## Video conversion on the GPU (NVENC)

New installs use the GPU for H.265 and the CPU for H.264 (older ones stay on CPU). An admin can change this in **Admin > Configurações Globais > Conversão de vídeo**, and each profile can ask for CPU or GPU (see [CONVERSION.md](CONVERSION.md)). The
option is only enabled if the `indexer` managed to encode a test clip when it started, and the page shows the reason if not.

The server/headless driver does not include the encoding library. `sudo scripts/install-nvidia.sh` adds it, or install it
by hand, then recreate the container:

```bash
sudo apt install -y libnvidia-encode-<version>-server    # same version as the driver
sudo systemctl restart nvidia-cdi-refresh.service        # updates the list of libraries Docker passes to containers
docker compose up -d --force-recreate indexer
docker compose logs indexer | grep "GPU NVIDIA"          # expect: h264, h265
```

Measured on an RTX 3060 against an 8-core VM (two 5 s clips, balanced quality, `medium` speed, similar SSIM):

| | Time, GPU vs CPU | File size, GPU vs CPU |
|---|---|---|
| H.264 | about the same | 24–80% larger |
| H.265 | 5–7x faster | 34–87% larger |

So the GPU pays off mostly for H.265, or to keep the CPU free. For the smallest file, use the CPU.

If the GPU fails on a video, that conversion is redone on the CPU. Some datacenter GPUs have no NVENC.
AMD (AMF/VAAPI) and Intel (Quick Sync/VAAPI) have similar encoders, but VidFind does not support them yet.

## Managing models (`scripts/models.sh`)

Run it in the stack folder (where `docker-compose.yml` and `.env` live):

```bash
scripts/models.sh status                        # models in use, installed, queue, free disk
scripts/models.sh list                          # curated catalog (presets/models.tsv) + installed / in use
scripts/models.sh list --installed              # everything installed in Ollama
scripts/models.sh preset nvidia-12gb            # apply a preset (replaces keys in .env, no appending)
scripts/models.sh set vision qwen2.5vl:7b       # change one model: vision | translate | embed
scripts/models.sh set score 0.65                # SEMANTIC_MIN_SCORE
scripts/models.sh reprocess-scenes [--interval N]   # re-describe scenes of every video
scripts/models.sh prune                         # remove Ollama models not in use
```

- Backs up `.env` before any change and keeps a single line per key.
- Refuses to run while jobs are queued/running (`--wait` waits for the queue); restarts only
  what is needed with `--no-deps`, so Ollama is not restarted under a running job.
- Pulls the model before switching. Models outside the catalog, or marked
  `nao-recomendado` / `incompativel`, ask for confirmation.
- Changing the **vision** model offers to reprocess scenes (old scenes of each video are deleted
  when its job starts — `replace_scenes`). Changing the **embed** model reminds you to recalibrate
  `SEMANTIC_MIN_SCORE`. `-y` answers yes to every question.
- More models: <https://ollama.com/search?c=vision> and `?c=embedding`. Update
  `presets/models.tsv` after each comparison.

## Vision model comparison

Tested 2026-12-23 on the test VM (RTX 3060 12 GB, Ollama 0.40.25): 6 frames from 2 videos
(720p proxies), each with the previous prompt and the current restrictive prompt + temperature 0.1.
Ground truth: an interview in a kitchen (pendant lamps, wooden cabinets, black marble island).

| Model | Setting right | Invented | Time/frame | Portuguese |
|---|---|---|---|---|
| `qwen2.5vl:7b` | 12/12 | almost nothing | 1–2.5 s | good |
| `minicpm-v` | 12/12 | details ("black tie", odd objects) | 1–2 s | poor |
| `llava:13b` | 0/12 ("office / meeting room") | bookshelf, books, window with curtains; 1 refusal | 5–14 s | good |
| `llama3.2-vision:11b` | — | — | — | fails to load (`mllama`) |

Second round (same day, 10 new frames from 8 more interviews, restrictive prompt only).
Ground truth checked by eye: a woman seated in a kitchen with a dark green marble island,
lit wooden base and wicker pendant lamps.

| Model | Description quality | Invented | Time/frame |
|---|---|---|---|
| `qwen2.5vl:7b` | 10/10: hair, glasses, clothes, green marble | almost nothing | ~2.5 s |
| `minicpm-v` | 10/10 setting, but vaguer (no hair colour, one-line answers) | little; mixes English ("counter") | ~1.8 s |
| `qwen2.5vl:3b` | setting right, misses glasses in every frame | "reception area", "leather chair", "leather pants", wrong marble colours | ~1.8 s |

Recommendation: **`qwen2.5vl:7b`** as default (12/16/24 GB presets). Alternatives: `minicpm-v`
(slightly lower VRAM, weaker text); `qwen2.5vl:3b` is usable for the 8 GB preset when VRAM is the limit,
but expect invented details. Caveat: all videos so far are interviews in the same location — re-run
`scripts/vision-bench.py` (frames can be passed as `path:sec,...`) with outdoor scenes, products and
on-screen text. Changing the model requires reprocessing scenes.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `could not select device driver "nvidia"` | NVIDIA Container Toolkit missing, or `nvidia-ctk runtime configure` not run. Restart Docker afterwards. |
| Whisper log says `device cpu` | The overlay isn't active. Check `COMPOSE_FILE` in `.env` and run `docker compose config \| grep latest-gpu`. |
| `ollama ps` shows `CPU` or a CPU/GPU split | The model doesn't fit next to Whisper. Use a smaller preset, lower `ASR_MODEL`, or use `ASR_QUANTIZATION=int8`. |
| Scenes are slow even on GPU | Make sure `OLLAMA_TRANSLATE_MODEL` is a text model (e.g. `qwen2.5:7b`). Using the vision model for translation is slow and swaps memory. |
| `nvidia-smi` doesn't list the container processes | Normal in some setups (PID namespaces). Trust `ollama ps` and the memory usage instead. |
