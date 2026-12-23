#!/usr/bin/env bash
# Gerencia os modelos Ollama do VidFind: lista, aplica preset, troca modelo,
# reprocessa cenas e remove modelos sem uso. Roda na pasta do stack (onde está
# o docker-compose.yml e o .env). Ver docs/GPU.md → "Gerenciar modelos".
#
#   scripts/models.sh status
#   scripts/models.sh list [--installed]
#   scripts/models.sh preset <nome>                 (presets/<nome>.env)
#   scripts/models.sh set vision|translate|embed <modelo> [-y]
#   scripts/models.sh set score <0..1>              (SEMANTIC_MIN_SCORE)
#   scripts/models.sh reprocess-scenes [--interval N] [-y]
#   scripts/models.sh prune [-y]
#
# Regras: faz backup do .env antes de mudar; substitui a chave (não anexa);
# recusa mexer com job rodando (use --wait para esperar a fila esvaziar);
# reinicia só o necessário, sempre com --no-deps (não derruba o Ollama).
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
  read -r -p "$1 [s/N] " ans
  [[ "$ans" =~ ^[sSyY]$ ]]
}

# ── .env ─────────────────────────────────────────────────────────────────────
[ -f "$ENV_FILE" ] || die "arquivo $ENV_FILE não encontrado em $ROOT"

env_has() { grep -qE "^$1=" "$ENV_FILE"; }
env_get() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true; }

backup_env() {
  [ "$BACKED_UP" = 1 ] && return
  local bk="$ENV_FILE.bak-$(date +%Y%m%d%H%M%S)"
  cp "$ENV_FILE" "$bk"; BACKED_UP=1
  info "backup do .env em $bk"
}

# Remove todas as ocorrências e grava uma só no fim (o .env deixa de acumular).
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

# Modelos efetivos (mesmos padrões do docker-compose.yml / indexer).
vision_model()    { local v; v="$(env_get OLLAMA_MODEL)"; echo "${v:-$DEFAULT_VISION}"; }
translate_model() { local v; v="$(env_get OLLAMA_TRANSLATE_MODEL)"; echo "${v:-$(vision_model)}"; }
embed_model()     { if env_has OLLAMA_EMBED_MODEL; then env_get OLLAMA_EMBED_MODEL; else echo "$DEFAULT_EMBED"; fi; }
in_use()          { { vision_model; translate_model; embed_model; } | sed '/^$/d' | sort -u; }

role_key() {
  case "$1" in
    vision) echo OLLAMA_MODEL ;; translate) echo OLLAMA_TRANSLATE_MODEL ;;
    embed) echo OLLAMA_EMBED_MODEL ;; score) echo SEMANTIC_MIN_SCORE ;;
    *) die "função inválida: $1 (use vision | translate | embed | score)" ;;
  esac
}

# ── Docker / Ollama ──────────────────────────────────────────────────────────
container_up() { docker ps --format '{{.Names}}' | grep -qx "$1"; }

installed_models() {
  container_up "$OLLAMA_C" || die "container $OLLAMA_C não está rodando"
  docker exec "$OLLAMA_C" ollama list | awk 'NR>1 {print $1"\t"$3" "$4}'
}

is_installed() {
  local m="$1"; [[ "$m" == *:* ]] || m="$m:latest"
  installed_models | cut -f1 | grep -qx "$m"
}

pull_model() {
  [ -n "$1" ] || return 0
  if is_installed "$1"; then info "$1 já instalado"; return; fi
  info "baixando $1 no Ollama…"
  docker exec "$OLLAMA_C" ollama pull "$1" >/dev/null || die "falha ao baixar $1"
}

# Python dentro do container web (tem o shared/db.py e o SQLite).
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
    info "aguardando a fila esvaziar ($n job(s))…"
    while [ "$(active_jobs)" != 0 ]; do sleep 15; done
  else
    die "há $n job(s) na fila/rodando. Espere terminar ou use --wait."
  fi
}

restart() { info "reiniciando: $*"; docker compose up -d --no-deps "$@" >/dev/null; }

catalog_status() { awk -F'\t' -v m="$1" '!/^#/ && $2==m {print $4; exit}' "$CATALOG"; }

# ── comandos ─────────────────────────────────────────────────────────────────
cmd_status() {
  echo "Modelos em uso (.env):"
  local score; score="$(env_get SEMANTIC_MIN_SCORE)"
  printf '  %-10s %s\n' vision "$(vision_model)" translate "$(translate_model)" \
    embed "$(embed_model)" score "${score:-0.72 (padrão)}"
  echo "Perfil: COMPOSE_FILE=$(env_get COMPOSE_FILE || true)"
  echo "Fila: $(active_jobs) job(s) ativo(s)"
  echo "Instalados no Ollama:"
  installed_models | sed 's/^/  /'
  echo "Disco ($(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)):"
  df -h "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)" | tail -1 | awk '{print "  livre "$4" de "$2" ("$5" usado)"}'
}

cmd_list() {
  local inst used
  inst="$(installed_models | cut -f1)"
  used="$(in_use)"
  if [ "${1:-}" = "--installed" ]; then
    printf '%-34s %-10s %s\n' MODELO TAMANHO "EM USO"
    installed_models | while IFS=$'\t' read -r m size; do
      local mark=""; grep -qx "${m%:latest}" <<<"$used" || grep -qx "$m" <<<"$used" && mark="●"
      printf '%-34s %-10s %s\n' "$m" "$size" "$mark"
    done
    return
  fi
  printf '%-13s%-27s%-9s%-17s%-5s%-4s%s\n' "FUNÇÃO" MODELO TAMANHO STATUS INST USO NOTAS
  while IFS=$'\t' read -r role model size status notes; do
    [[ -z "$role" || "$role" == \#* ]] && continue
    local full="$model"; [[ "$full" == *:* ]] || full="$full:latest"
    local i="não" u=""
    grep -qx "$full" <<<"$inst" && i="sim"
    case "$role" in
      vision)    [ "$(vision_model)" = "$model" ] && u="●" ;;
      translate) [ "$(translate_model)" = "$model" ] && u="●" ;;
      embed)     [ "$(embed_model)" = "$model" ] && u="●" ;;
    esac
    printf '%-11s%-27s%-9s%-17s%-5s%-4s%s\n' "$role" "$model" "$size" "$status" "$i" "$u" "$notes"
  done < "$CATALOG"
  echo
  echo "Outros modelos: https://ollama.com/search?c=vision  |  ?c=embedding"
  echo "Qualquer modelo pode ser usado com 'set'; fora do catálogo ele não foi validado."
}

cmd_preset() {
  local name="${1:-}"; [ -n "$name" ] || die "uso: preset <$(ls presets/*.env | xargs -n1 basename | sed 's/\.env$//' | paste -sd'|')>"
  local file="presets/$name.env"; [ -f "$file" ] || die "preset não encontrado: $file"
  require_idle
  local old_vision old_embed; old_vision="$(vision_model)"; old_embed="$(embed_model)"
  # Chaves que algum preset define: as ausentes no novo preset são removidas
  # (ex.: COMPOSE_FILE ao voltar de NVIDIA para CPU).
  local key
  for key in $(cat presets/*.env | grep -oE '^[A-Z_]+=' | tr -d = | sort -u); do
    grep -qE "^$key=" "$file" || env_unset "$key"
  done
  while IFS= read -r line; do
    [[ "$line" =~ ^[A-Z_]+= ]] || continue
    env_set "${line%%=*}" "${line#*=}"
  done < "$file"
  info "preset $name aplicado"
  pull_model "$(vision_model)"; pull_model "$(translate_model)"; pull_model "$(embed_model)"
  info "recriando os serviços com a nova configuração…"
  docker compose up -d >/dev/null
  after_change "$old_vision" "$old_embed"
}

after_change() {
  if [ "$1" != "$(vision_model)" ]; then
    warn "modelo de visão mudou ($1 → $(vision_model)). As cenas já indexadas continuam com o modelo antigo."
    confirm "Reprocessar as cenas de todos os vídeos agora?" && cmd_reprocess
  fi
  if [ "$2" != "$(embed_model)" ]; then
    warn "modelo de embeddings mudou ($2 → $(embed_model)). O Meilisearch revetoriza o acervo sozinho;"
    warn "cada modelo tem sua escala: recalibre SEMANTIC_MIN_SCORE (docs/SEMANTIC-SEARCH.md)."
  fi
  return 0
}

cmd_set() {
  local role="${1:-}" value="${2:-}"
  [ -n "$role" ] && [ -n "$value" ] || die "uso: set vision|translate|embed <modelo>  ou  set score <0..1>"
  local key; key="$(role_key "$role")"
  if [ "$role" = score ]; then
    [[ "$value" =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || die "score deve estar entre 0 e 1"
    env_set "$key" "$value"; restart web
    info "SEMANTIC_MIN_SCORE=$value"; return
  fi
  local st; st="$(catalog_status "$value")"
  case "$st" in
    "") warn "$value não está no catálogo (presets/models.tsv): não foi validado no VidFind."
        confirm "Usar mesmo assim?" || exit 1 ;;
    nao-recomendado|incompativel)
        warn "$value está marcado como '$st' no catálogo."
        confirm "Usar mesmo assim?" || exit 1 ;;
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
  [ "$n" != 0 ] || { info "nenhum vídeo no catálogo"; return; }
  local iv="${INTERVAL:-}"
  echo "Reprocessar cenas de $n vídeo(s) com $(vision_model) (intervalo ${iv:-padrão do sistema})."
  echo "As cenas antigas de cada vídeo são apagadas quando o job dele começa. Legendas não mudam."
  confirm "Enfileirar?" || return 0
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
  info "acompanhe em /admin ou: docker compose logs -f indexer"
}

cmd_prune() {
  local used; used="$(in_use)"
  local -a rm_list=()
  while IFS=$'\t' read -r m size; do
    grep -qx "$m" <<<"$used" || grep -qx "${m%:latest}" <<<"$used" || rm_list+=("$m ($size)")
  done < <(installed_models)
  [ "${#rm_list[@]}" -gt 0 ] || { info "nenhum modelo sem uso"; return; }
  echo "Modelos instalados que não estão em uso:"; printf '  %s\n' "${rm_list[@]}"
  confirm "Remover esses modelos do Ollama?" || return 0
  local item
  for item in "${rm_list[@]}"; do docker exec "$OLLAMA_C" ollama rm "${item%% *}" >/dev/null && info "removido ${item%% *}"; done
}

# ── main ─────────────────────────────────────────────────────────────────────
CMD="${1:-}"; [ $# -gt 0 ] && shift
ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes) YES=1 ;;
    --wait) WAIT=1 ;;
    --interval) shift; INTERVAL="${1:-}"; [[ "$INTERVAL" =~ ^([2-9]|10)$ ]] || die "--interval entre 2 e 10" ;;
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
