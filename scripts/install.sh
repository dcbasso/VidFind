#!/usr/bin/env bash
# Installs or updates VidFind on a server that already has Docker: creates .env (with generated keys),
# picks the hardware profile, turns AI upscaling on or off, starts the containers and downloads the models.
# Safe to run again: an existing .env is preserved. See docs/INSTALL.md.
#
#   scripts/install.sh --check                 only shows what was detected; changes nothing
#   scripts/install.sh                         installs, asking for whatever is needed
#   VIDEOS_PATH=/videos ADMIN_EMAIL=a@b.c ADMIN_PASSWORD=... scripts/install.sh -y
#
# Options: --preset <name> (presets/<name>.env), --upscaling, --no-upscaling, --imagegen, --no-imagegen, --tts, --no-tts, --no-start, -y
#          --rtx-vsr / --no-rtx-vsr, --seedvr2 / --no-seedvr2  (engines that require an NVIDIA card)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-.env}"
CHECK=0; YES=0; START=1; UPSCALING=""; PRESET=""; RTX=""; SEEDVR=""; IMAGEGEN=""; TTS=""

die()  { echo "❌ $*" >&2; exit 1; }
info() { echo "• $*"; }
ok()   { echo "✅ $*"; }
warn() { echo "⚠️  $*"; }

confirm() {            # without -y: asks; with -y: no (nothing optional is turned on without asking)
  [ "$YES" = 1 ] && return 1
  local a=""; read -r -p "$1 [y/N] " a || true
  [[ "$a" =~ ^[sSyY]$ ]]
}

ask() {                # ask VARIABLE "question" [--secret]
  local var="$1" val="${!1:-}"
  if [ -z "$val" ]; then
    [ "$YES" = 1 ] && die "with -y, set $var in the environment"
    if [ "${3:-}" = "--secret" ]; then read -r -s -p "$2: " val; echo; else read -r -p "$2: " val; fi
  fi
  [ -n "$val" ] || die "$var cannot be empty"
  printf -v "$var" '%s' "$val"
}

env_get() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- || true; }
env_set() {            # replaces the key (does not pile up lines)
  local tmp; tmp="$(mktemp)"
  grep -vE "^$1=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"; rm -f "$tmp"
}

random_key() { od -An -N "$1" -tx1 /dev/urandom | tr -d ' \n'; }

vram_mb() {
  command -v nvidia-smi >/dev/null 2>&1 || return 0
  nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | sort -nr | head -n1 || true
}

docker_has_nvidia() {
  docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -q nvidia \
    || { command -v nvidia-ctk >/dev/null 2>&1; }
}

suggest_preset() {     # "12 GB" cards report a little less
  local mb; mb="$(vram_mb)"
  if [[ ! "$mb" =~ ^[0-9]+$ ]] || ! docker_has_nvidia; then echo cpu; return; fi
  if   [ "$mb" -ge 23000 ]; then echo nvidia-24gb
  elif [ "$mb" -ge 15000 ]; then echo nvidia-16gb
  elif [ "$mb" -ge 11000 ]; then echo nvidia-12gb
  elif [ "$mb" -ge 7000 ];  then echo nvidia-8gb
  else echo cpu; fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1 ;;
    -y|--yes) YES=1 ;;
    --no-start) START=0 ;;
    --upscaling) UPSCALING=1 ;;
    --no-upscaling) UPSCALING=0 ;;
    --imagegen) IMAGEGEN=1 ;;
    --no-imagegen) IMAGEGEN=0 ;;
    --tts) TTS=1 ;;
    --no-tts) TTS=0 ;;
    --rtx-vsr) RTX=1; UPSCALING=1 ;;
    --no-rtx-vsr) RTX=0 ;;
    --seedvr2) SEEDVR=1; UPSCALING=1 ;;
    --no-seedvr2) SEEDVR=0 ;;
    --preset) PRESET="${2:-}"; shift; [ -f "presets/$PRESET.env" ] || die "unknown preset: $PRESET" ;;
    -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
  shift
done

# ── Requirements ─────────────────────────────────────────────────────────────
command -v docker >/dev/null 2>&1 || die "Docker not found. Install it: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "the 'docker compose' plugin is missing"
docker info >/dev/null 2>&1 || die "no access to Docker (is it running? is your user in the docker group?)"

SUGGESTED="$(suggest_preset)"
if [ -n "$(vram_mb)" ]; then
  info "NVIDIA card: $(vram_mb) MB of VRAM"
  docker_has_nvidia || warn "Docker does not use the card yet: run 'sudo scripts/install-nvidia.sh' and then this script"
else
  info "no NVIDIA card: everything runs on the CPU"
fi
info "suggested profile: ${PRESET:-$SUGGESTED}"
info "configuration file: $([ -f "$ENV_FILE" ] && echo "$ENV_FILE (will be preserved)" || echo "$ENV_FILE (will be created)")"
[ "$CHECK" = 1 ] && exit 0

# ── .env ─────────────────────────────────────────────────────────────────────
if [ ! -f "$ENV_FILE" ]; then
  ask VIDEOS_PATH "Video folder (absolute path, writable)"
  [[ "$VIDEOS_PATH" = /* ]] || die "VIDEOS_PATH must be an absolute path"
  ask ADMIN_EMAIL "Administrator email"
  ask ADMIN_PASSWORD "Administrator password" --secret
  mkdir -p "$VIDEOS_PATH" || die "could not create $VIDEOS_PATH"
  (umask 077; cp .env.example "$ENV_FILE")
  chmod 600 "$ENV_FILE"
  env_set VIDEOS_PATH "$VIDEOS_PATH"
  env_set MEILI_MASTER_KEY "$(random_key 24)"
  env_set SECRET_KEY "$(random_key 32)"
  env_set ADMIN_EMAIL "$ADMIN_EMAIL"
  env_set ADMIN_PASSWORD "'${ADMIN_PASSWORD//\'/\\\'}'"
  PRESET="${PRESET:-$SUGGESTED}"
  ok "$ENV_FILE created, with new keys"
else
  cp "$ENV_FILE" "$ENV_FILE.bak-$(date +%Y%m%d%H%M%S)"
fi

if [ -n "$PRESET" ]; then
  [ "$PRESET" = cpu ] && { grep -vE "^(COMPOSE_FILE|ASR_QUANTIZATION)=" "$ENV_FILE" > "$ENV_FILE.tmp" || true; cat "$ENV_FILE.tmp" > "$ENV_FILE"; rm -f "$ENV_FILE.tmp"; }
  while IFS='=' read -r k v; do
    [[ "$k" =~ ^[A-Z_]+$ ]] && env_set "$k" "$v"
  done < "presets/$PRESET.env"
  ok "profile $PRESET applied"
fi

# ── AI upscaling ─────────────────────────────────────────────────────────────
if [ -z "$UPSCALING" ] && [[ "$(env_get COMPOSE_PROFILES)" != *upscaling* ]]; then
  confirm "Turn on AI upscaling? (image of several GB; very slow without an NVIDIA card)" && UPSCALING=1
fi
profiles="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e upscaling -e '' | paste -sd, - || true)"
case "$UPSCALING" in
  1) env_set COMPOSE_PROFILES "${profiles:+$profiles,}upscaling"; ok "AI upscaling turned on" ;;
  0) env_set COMPOSE_PROFILES "$profiles"; info "AI upscaling turned off"
     docker rm -f ad-search-upscaler >/dev/null 2>&1 || true ;;
esac

if [[ "$(env_get COMPOSE_PROFILES)" == *upscaling* ]]; then
  if [[ "$(env_get COMPOSE_FILE)" == *gpu* ]]; then
    if [ -z "$RTX" ] && [ -z "$(env_get UPSCALE_RTX_VSR)" ]; then
      confirm "Install RTX Video Super Resolution? (proprietary NVIDIA package, subject to its license)" && RTX=1
    fi
    if [ -z "$SEEDVR" ] && [ -z "$(env_get UPSCALE_SEEDVR2)" ] && [ "$(vram_mb || echo 0)" -ge 11000 ] 2>/dev/null; then
      confirm "Install SeedVR2? (best quality, slow; downloads a model of several GB)" && SEEDVR=1
    fi
  elif [ "$RTX" = 1 ] || [ "$SEEDVR" = 1 ]; then
    warn "RTX Video Super Resolution and SeedVR2 need an NVIDIA profile (--preset nvidia-...): they will not show up"
  fi
fi
[ -z "$RTX" ] || env_set UPSCALE_RTX_VSR "$RTX"
[ -z "$SEEDVR" ] || env_set UPSCALE_SEEDVR2 "$SEEDVR"
if [ "$RTX" = 1 ]; then
  driver="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1 || true)"
  if [ -n "$driver" ] && [ "$(printf '%s\n570.190\n' "$driver" | sort -V | head -n1)" != "570.190" ]; then
    warn "RTX Video Super Resolution requires driver 570.190 or newer (installed: $driver)"
  fi
  if ! ldconfig -p 2>/dev/null | grep -q libnvidia-ngx; then
    warn "libnvidia-ngx is missing ('headless' drivers do not ship it): without it RTX VSR does not show up. On Ubuntu: sudo apt install libnvidia-gl-<driver version> and start the upscaler again"
  fi
fi

# The CUDA upscaler image is large; a full disk in the middle of the build takes down what is already running.
if [[ "$(env_get COMPOSE_PROFILES)" == *upscaling* && "$(env_get COMPOSE_FILE)" == *gpu* ]] \
   && ! docker image inspect "$(basename "$ROOT" | tr '[:upper:]' '[:lower:]')-upscaler" >/dev/null 2>&1; then
  dir="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)"
  free="$(df -Pk "${dir:-/}" 2>/dev/null | awk 'NR==2 {print int($4 / 1048576)}' || true)"
  if [[ "$free" =~ ^[0-9]+$ ]] && [ "$free" -lt 35 ]; then
    warn "the NVIDIA upscaler image needs about 35 GB free to build; there are $free GB"
    [ "$START" = 0 ] || confirm "Build anyway?" \
      || die "nothing was built: free up space or run with --no-upscaling"
  fi
fi

# ── Creative area images ─────────────────────────────────────────────────────
if [[ "$(env_get COMPOSE_FILE)" == *gpu* ]]; then
  if [ -z "$IMAGEGEN" ] && [[ "$(env_get COMPOSE_PROFILES)" != *imagegen* ]] && [ "$(vram_mb || echo 0)" -ge 11000 ] 2>/dev/null; then
    confirm "Turn on image generation (Creative area)? (about 45 GB between image and models)" && IMAGEGEN=1
  fi
elif [ "$IMAGEGEN" = 1 ]; then
  warn "image generation needs an NVIDIA card (--preset nvidia-...): not turned on"; IMAGEGEN=0
fi
others="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e imagegen -e '' | paste -sd, - || true)"
case "${IMAGEGEN:-}" in
  1) env_set COMPOSE_PROFILES "${others:+$others,}imagegen"; ok "image generation turned on" ;;
  0) env_set COMPOSE_PROFILES "$others"; docker rm -f ad-search-imagegen >/dev/null 2>&1 || true ;;
esac

# ── Narration of created videos (runs on CPU) ────────────────────────────────
if [ -z "$TTS" ] && [[ "$(env_get COMPOSE_PROFILES)" != *tts* ]]; then
  confirm "Turn on narration of videos and audiobooks (Creative area)? (image of about 1 GB)" && TTS=1
fi
others="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e tts -e '' | paste -sd, - || true)"
case "${TTS:-}" in
  1) env_set COMPOSE_PROFILES "${others:+$others,}tts"; ok "narration turned on" ;;
  0) env_set COMPOSE_PROFILES "$others"; docker rm -f ad-search-tts >/dev/null 2>&1 || true ;;
esac

[ "$START" = 1 ] || { info "done. To start: docker compose up -d --build"; exit 0; }

# ── Start and download models ────────────────────────────────────────────────
info "building and starting the containers (the first time takes a while)"
docker compose up -d --build

if [[ "$(env_get COMPOSE_PROFILES)" == *imagegen* ]]; then
  info "downloading the image models (several GB; if it drops, run again and it resumes)"
  docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b \
    || warn "image models incomplete: docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b"
fi

models="$( { env_get OLLAMA_MODEL; env_get OLLAMA_TRANSLATE_MODEL; env_get OLLAMA_CHAT_MODEL; env_get OLLAMA_EMBED_MODEL; } | sed '/^$/d' | sort -u)"
for m in $models; do
  info "downloading model $m"
  for try in 1 2 3 4 5 6; do
    docker exec ad-search-ollama ollama pull "$m" && break
    [ "$try" = 6 ] && warn "could not download $m: later run 'docker exec ad-search-ollama ollama pull $m'" || sleep 5
  done
done

# the IP of the outbound route; `hostname -I` may start with a Docker internal network
ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n1 || true)"
ok "VidFind is up: http://${ip:-localhost}:8080"
info "sign in with the administrator email; in Admin > Global settings check the upscaling engines"
