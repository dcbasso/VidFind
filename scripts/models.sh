#!/usr/bin/env bash
# Manages VidFind's Ollama models: lists, applies a preset, swaps a model,
# reprocesses scenes and removes unused models. Runs from the stack folder (where
# docker-compose.yml and .env are). See docs/GPU.md → "Managing models".
#
#   scripts/models.sh status
#   scripts/models.sh list [--installed]
#   scripts/models.sh preset <name>                 (presets/<name>.env)
#   scripts/models.sh set vision|translate|embed <model> [-y]
#   scripts/models.sh set score <0..1>              (SEMANTIC_MIN_SCORE)
#   scripts/models.sh reprocess-scenes [--interval N] [-y]
#   scripts/models.sh prune [-y]
#
# Rules: backs up .env before changing it; replaces the key (does not append);
# refuses to act with a job running (use --wait to wait for the queue to empty);
# restarts only what is needed, always with --no-deps (does not take Ollama down).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-.env}"
CATALOG="presets/models.tsv"
OLLAMA_C="ad-search-ollama"
WEB_C="ad-search-web"
DEFAULT_VISION="qwen2.5vl:7b"
DEFAULT_EMBED="paraphrase-multilingual"

YES=0; WAIT=0; INTERVAL=""; BACKED_UP=0

die()  { echo "❌ $*" >&2; exit 1; }
info() { echo "• $*"; }
warn() { echo "⚠️  $*"; }

confirm() {
  [ "$YES" = 1 ] && return 0
  read -r -p "$1 [y/N] " ans
  [[ "$ans" =~ ^[sSyY]$ ]]
}

# ── .env ─────────────────────────────────────────────────────────────────────
[ -f "$ENV_FILE" ] || die "file $ENV_FILE not found in $ROOT"

env_has() { grep -qE "^$1=" "$ENV_FILE"; }
env_get() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true; }

backup_env() {
  [ "$BACKED_UP" = 1 ] && return
  local bk="$ENV_FILE.bak-$(date +%Y%m%d%H%M%S)"
  cp "$ENV_FILE" "$bk"; BACKED_UP=1
  info ".env backed up to $bk"
}

# Removes every occurrence and writes a single one at the end (.env stops piling up).
env_set() {
  backup_env
  local tmp; tmp="$(mktemp)"
  grep -vE "^$1=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"; rm -f "$tmp"
}

env_unset() {
  env_has "$1" || return 0
  backup_env
  local tmp; tmp="$(mktemp)"
  grep -vE "^$1=" "$ENV_FILE" > "$tmp" || true
  cat "$tmp" > "$ENV_FILE"; rm -f "$tmp"
}

# Effective models (same defaults as docker-compose.yml / indexer).
vision_model()    { local v; v="$(env_get OLLAMA_MODEL)"; echo "${v:-$DEFAULT_VISION}"; }
translate_model() { local v; v="$(env_get OLLAMA_TRANSLATE_MODEL)"; echo "${v:-$(vision_model)}"; }
embed_model()     { if env_has OLLAMA_EMBED_MODEL; then env_get OLLAMA_EMBED_MODEL; else echo "$DEFAULT_EMBED"; fi; }
in_use()          { { vision_model; translate_model; embed_model; } | sed '/^$/d' | sort -u; }

role_key() {
  case "$1" in
    vision) echo OLLAMA_MODEL ;; translate) echo OLLAMA_TRANSLATE_MODEL ;;
    embed) echo OLLAMA_EMBED_MODEL ;; score) echo SEMANTIC_MIN_SCORE ;;
    *) die "invalid role: $1 (use vision | translate | embed | score)" ;;
  esac
}

# ── Docker / Ollama ──────────────────────────────────────────────────────────
container_up() { docker ps --format '{{.Names}}' | grep -qx "$1"; }

installed_models() {
  container_up "$OLLAMA_C" || die "container $OLLAMA_C is not running"
  docker exec "$OLLAMA_C" ollama list | awk 'NR>1 {print $1"\t"$3" "$4}'
}

is_installed() {
  local m="$1"; [[ "$m" == *:* ]] || m="$m:latest"
  installed_models | cut -f1 | grep -qx "$m"
}

pull_model() {
  [ -n "$1" ] || return 0
  if is_installed "$1"; then info "$1 already installed"; return; fi
  info "downloading $1 into Ollama…"
  docker exec "$OLLAMA_C" ollama pull "$1" >/dev/null || die "failed to download $1"
}

# Python inside the web container (it has shared/db.py and SQLite).
web_py() { docker exec -i "$WEB_C" python - "$@"; }

active_jobs() {
  container_up "$WEB_C" || { echo 0; return; }
  web_py <<'PY'
import sys; sys.path.insert(0, "/app")
from shared.db import list_jobs
print(sum(1 for j in list_jobs(limit=500) if j["status"] in ("running", "queued", "canceling")))
PY
}

require_idle() {
  local n; n="$(active_jobs)"
  [ "$n" = 0 ] && return
  if [ "$WAIT" = 1 ]; then
    info "waiting for the queue to empty ($n job(s))…"
    while [ "$(active_jobs)" != 0 ]; do sleep 15; done
  else
    die "there are $n job(s) queued/running. Wait for them to finish or use --wait."
  fi
}

restart() { info "restarting: $*"; docker compose up -d --no-deps "$@" >/dev/null; }

catalog_status() { awk -F'\t' -v m="$1" '!/^#/ && $2==m {print $4; exit}' "$CATALOG"; }

# ── commands ─────────────────────────────────────────────────────────────────
cmd_status() {
  echo "Models in use (.env):"
  local score; score="$(env_get SEMANTIC_MIN_SCORE)"
  printf '  %-10s %s\n' vision "$(vision_model)" translate "$(translate_model)" \
    embed "$(embed_model)" score "${score:-0.72 (default)}"
  echo "Profile: COMPOSE_FILE=$(env_get COMPOSE_FILE || true)"
  echo "Queue: $(active_jobs) active job(s)"
  echo "Installed in Ollama:"
  installed_models | sed 's/^/  /'
  echo "Disk ($(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)):"
  df -h "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)" | tail -1 | awk '{print "  free "$4" of "$2" ("$5" used)"}'
}

cmd_list() {
  local inst used
  inst="$(installed_models | cut -f1)"
  used="$(in_use)"
  if [ "${1:-}" = "--installed" ]; then
    printf '%-34s %-10s %s\n' MODEL SIZE "IN USE"
    installed_models | while IFS=$'\t' read -r m size; do
      local mark=""; grep -qx "${m%:latest}" <<<"$used" || grep -qx "$m" <<<"$used" && mark="●"
      printf '%-34s %-10s %s\n' "$m" "$size" "$mark"
    done
    return
  fi
  printf '%-11s%-27s%-9s%-17s%-5s%-4s%s\n' "ROLE" MODEL SIZE STATUS INST USE NOTES
  while IFS=$'\t' read -r role model size status notes; do
    [[ -z "$role" || "$role" == \#* ]] && continue
    local full="$model"; [[ "$full" == *:* ]] || full="$full:latest"
    local i="no" u=""
    grep -qx "$full" <<<"$inst" && i="yes"
    case "$role" in
      vision)    [ "$(vision_model)" = "$model" ] && u="●" ;;
      translate) [ "$(translate_model)" = "$model" ] && u="●" ;;
      embed)     [ "$(embed_model)" = "$model" ] && u="●" ;;
    esac
    printf '%-11s%-27s%-9s%-17s%-5s%-4s%s\n' "$role" "$model" "$size" "$status" "$i" "$u" "$notes"
  done < "$CATALOG"
  echo
  echo "Other models: https://ollama.com/search?c=vision  |  ?c=embedding"
  echo "Any model can be used with 'set'; outside the catalog it has not been validated."
}

cmd_preset() {
  local name="${1:-}"; [ -n "$name" ] || die "usage: preset <$(ls presets/*.env | xargs -n1 basename | sed 's/\.env$//' | paste -sd'|')>"
  local file="presets/$name.env"; [ -f "$file" ] || die "preset not found: $file"
  require_idle
  local old_vision old_embed; old_vision="$(vision_model)"; old_embed="$(embed_model)"
  # Keys that some preset defines: those absent from the new preset are removed
  # (e.g. COMPOSE_FILE when going back from NVIDIA to CPU).
  local key
  for key in $(cat presets/*.env | grep -oE '^[A-Z_]+=' | tr -d = | sort -u); do
    grep -qE "^$key=" "$file" || env_unset "$key"
  done
  while IFS= read -r line; do
    [[ "$line" =~ ^[A-Z_]+= ]] || continue
    env_set "${line%%=*}" "${line#*=}"
  done < "$file"
  info "preset $name applied"
  pull_model "$(vision_model)"; pull_model "$(translate_model)"; pull_model "$(embed_model)"
  info "recreating the services with the new configuration…"
  docker compose up -d >/dev/null
  after_change "$old_vision" "$old_embed"
}

after_change() {
  if [ "$1" != "$(vision_model)" ]; then
    warn "vision model changed ($1 → $(vision_model)). Already indexed scenes keep the old model."
    confirm "Reprocess the scenes of all videos now?" && cmd_reprocess
  fi
  if [ "$2" != "$(embed_model)" ]; then
    warn "embedding model changed ($2 → $(embed_model)). Meilisearch re-vectorizes the archive on its own;"
    warn "each model has its own scale: recalibrate SEMANTIC_MIN_SCORE (docs/SEMANTIC-SEARCH.md)."
  fi
  return 0
}

cmd_set() {
  local role="${1:-}" value="${2:-}"
  [ -n "$role" ] && [ -n "$value" ] || die "usage: set vision|translate|embed <model>  or  set score <0..1>"
  local key; key="$(role_key "$role")"
  if [ "$role" = score ]; then
    [[ "$value" =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || die "score must be between 0 and 1"
    env_set "$key" "$value"; restart web
    info "SEMANTIC_MIN_SCORE=$value"; return
  fi
  local st; st="$(catalog_status "$value")"
  case "$st" in
    "") warn "$value is not in the catalog (presets/models.tsv): it has not been validated in VidFind."
        confirm "Use it anyway?" || exit 1 ;;
    not-recommended|incompatible)
        warn "$value is marked as '$st' in the catalog."
        confirm "Use it anyway?" || exit 1 ;;
  esac
  require_idle
  local old_vision old_embed; old_vision="$(vision_model)"; old_embed="$(embed_model)"
  pull_model "$value"
  env_set "$key" "$value"
  restart indexer
  info "$key=$value"
  after_change "$old_vision" "$old_embed"
}

cmd_reprocess() {
  require_idle
  local n; n="$(web_py <<'PY'
import sys; sys.path.insert(0, "/app")
from shared.db import list_catalog_videos
print(len(list_catalog_videos()))
PY
)"
  [ "$n" != 0 ] || { info "no videos in the catalog"; return; }
  local iv="${INTERVAL:-}"
  echo "Reprocess the scenes of $n video(s) with $(vision_model) (interval ${iv:-system default})."
  echo "Each video's old scenes are deleted when its job starts. Subtitles do not change."
  confirm "Queue them?" || return 0
  web_py "${iv:-}" <<'PY'
import sys; sys.path.insert(0, "/app")
from shared.db import list_catalog_videos, create_job, get_job_detail, get_setting
iv = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else get_setting("default_timebox_interval", "10")
for v in list_catalog_videos():
    last = get_job_detail(v["latest_job_id"]) if v.get("latest_job_id") else None
    extra = (last or {}).get("options", {}).get("extra_langs", [])
    j = create_job(video_id=v["id"], created_by=None, options={
        "primary_lang": v.get("primary_lang") or "pt-BR", "extra_langs": extra,
        "generate_subtitles": False, "generate_scenes": True, "replace_scenes": True,
        "timebox_interval": int(iv), "resolutions": [],
    })
    print(f"  job #{j['id']}: {v['name']} (+{','.join(extra) or '-'})")
PY
  info "follow it in /admin or: docker compose logs -f indexer"
}

cmd_prune() {
  local used; used="$(in_use)"
  local -a rm_list=()
  while IFS=$'\t' read -r m size; do
    grep -qx "$m" <<<"$used" || grep -qx "${m%:latest}" <<<"$used" || rm_list+=("$m ($size)")
  done < <(installed_models)
  [ "${#rm_list[@]}" -gt 0 ] || { info "no unused models"; return; }
  echo "Installed models that are not in use:"; printf '  %s\n' "${rm_list[@]}"
  confirm "Remove these models from Ollama?" || return 0
  local item
  for item in "${rm_list[@]}"; do docker exec "$OLLAMA_C" ollama rm "${item%% *}" >/dev/null && info "removed ${item%% *}"; done
}

# ── main ─────────────────────────────────────────────────────────────────────
CMD="${1:-}"; [ $# -gt 0 ] && shift
ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes) YES=1 ;;
    --wait) WAIT=1 ;;
    --interval) shift; INTERVAL="${1:-}"; [[ "$INTERVAL" =~ ^([2-9]|10)$ ]] || die "--interval between 2 and 10" ;;
    *) ARGS+=("$1") ;;
  esac
  shift
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

case "$CMD" in
  status) cmd_status ;;
  list) cmd_list "$@" ;;
  preset) cmd_preset "$@" ;;
  set) cmd_set "$@" ;;
  reprocess-scenes) cmd_reprocess ;;
  prune) cmd_prune ;;
  *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; [ -z "$CMD" ] || exit 1 ;;
esac
