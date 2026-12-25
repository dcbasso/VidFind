#!/usr/bin/env bash
# Instala ou atualiza o VidFind num servidor que já tem Docker: cria o .env (com chaves geradas),
# escolhe o perfil de hardware, liga ou não o upscaling por IA, sobe os containers e baixa os modelos.
# Pode rodar de novo: um .env existente é preservado. Ver docs/INSTALL.md.
#
#   scripts/install.sh --check                 só mostra o que foi detectado; não muda nada
#   scripts/install.sh                         instala, perguntando o que precisar
#   VIDEOS_PATH=/videos ADMIN_EMAIL=a@b.c ADMIN_PASSWORD=... scripts/install.sh -y
#
# Opções: --preset <nome> (presets/<nome>.env), --upscaling, --no-upscaling, --imagegen, --no-imagegen, --tts, --no-tts, --no-start, -y
#         --rtx-vsr / --no-rtx-vsr, --seedvr2 / --no-seedvr2  (motores que exigem placa NVIDIA)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-.env}"
CHECK=0; YES=0; START=1; UPSCALING=""; PRESET=""; RTX=""; SEEDVR=""; IMAGEGEN=""; TTS=""

die()  { echo "❌ $*" >&2; exit 1; }
info() { echo "• $*"; }
ok()   { echo "✅ $*"; }
warn() { echo "⚠️  $*"; }

confirm() {            # sem -y: pergunta; com -y: não (nada opcional é ligado sem pedir)
  [ "$YES" = 1 ] && return 1
  local a=""; read -r -p "$1 [s/N] " a || true
  [[ "$a" =~ ^[sSyY]$ ]]
}

ask() {                # ask VARIAVEL "pergunta" [--secret]
  local var="$1" val="${!1:-}"
  if [ -z "$val" ]; then
    [ "$YES" = 1 ] && die "com -y, informe $var no ambiente"
    if [ "${3:-}" = "--secret" ]; then read -r -s -p "$2: " val; echo; else read -r -p "$2: " val; fi
  fi
  [ -n "$val" ] || die "$var não pode ficar vazio"
  printf -v "$var" '%s' "$val"
}

env_get() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- || true; }
env_set() {            # troca a chave (não acumula linhas)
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

suggest_preset() {     # placas "de 12 GB" informam um pouco menos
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
    --preset) PRESET="${2:-}"; shift; [ -f "presets/$PRESET.env" ] || die "preset desconhecido: $PRESET" ;;
    -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "opção desconhecida: $1 (veja --help)" ;;
  esac
  shift
done

# ── Pré-requisitos ───────────────────────────────────────────────────────────
command -v docker >/dev/null 2>&1 || die "Docker não encontrado. Instale: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "falta o plugin 'docker compose'"
docker info >/dev/null 2>&1 || die "sem acesso ao Docker (ele está rodando? seu usuário está no grupo docker?)"

SUGGESTED="$(suggest_preset)"
if [ -n "$(vram_mb)" ]; then
  info "placa NVIDIA: $(vram_mb) MB de VRAM"
  docker_has_nvidia || warn "o Docker ainda não usa a placa: rode 'sudo scripts/install-nvidia.sh' e depois este script"
else
  info "sem placa NVIDIA: tudo roda na CPU"
fi
info "perfil sugerido: ${PRESET:-$SUGGESTED}"
info "arquivo de configuração: $([ -f "$ENV_FILE" ] && echo "$ENV_FILE (será preservado)" || echo "$ENV_FILE (será criado)")"
[ "$CHECK" = 1 ] && exit 0

# ── .env ─────────────────────────────────────────────────────────────────────
if [ ! -f "$ENV_FILE" ]; then
  ask VIDEOS_PATH "Pasta dos vídeos (caminho absoluto, com permissão de escrita)"
  [[ "$VIDEOS_PATH" = /* ]] || die "VIDEOS_PATH precisa ser um caminho absoluto"
  ask ADMIN_EMAIL "E-mail do administrador"
  ask ADMIN_PASSWORD "Senha do administrador" --secret
  mkdir -p "$VIDEOS_PATH" || die "não consegui criar $VIDEOS_PATH"
  (umask 077; cp .env.example "$ENV_FILE")
  chmod 600 "$ENV_FILE"
  env_set VIDEOS_PATH "$VIDEOS_PATH"
  env_set MEILI_MASTER_KEY "$(random_key 24)"
  env_set SECRET_KEY "$(random_key 32)"
  env_set ADMIN_EMAIL "$ADMIN_EMAIL"
  env_set ADMIN_PASSWORD "'${ADMIN_PASSWORD//\'/\\\'}'"
  PRESET="${PRESET:-$SUGGESTED}"
  ok "$ENV_FILE criado, com chaves novas"
else
  cp "$ENV_FILE" "$ENV_FILE.bak-$(date +%Y%m%d%H%M%S)"
fi

if [ -n "$PRESET" ]; then
  [ "$PRESET" = cpu ] && { grep -vE "^(COMPOSE_FILE|ASR_QUANTIZATION)=" "$ENV_FILE" > "$ENV_FILE.tmp" || true; cat "$ENV_FILE.tmp" > "$ENV_FILE"; rm -f "$ENV_FILE.tmp"; }
  while IFS='=' read -r k v; do
    [[ "$k" =~ ^[A-Z_]+$ ]] && env_set "$k" "$v"
  done < "presets/$PRESET.env"
  ok "perfil $PRESET aplicado"
fi

# ── Upscaling por IA ─────────────────────────────────────────────────────────
if [ -z "$UPSCALING" ] && [[ "$(env_get COMPOSE_PROFILES)" != *upscaling* ]]; then
  confirm "Ligar o upscaling por IA? (imagem de vários GB; sem placa NVIDIA é muito lento)" && UPSCALING=1
fi
profiles="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e upscaling -e '' | paste -sd, - || true)"
case "$UPSCALING" in
  1) env_set COMPOSE_PROFILES "${profiles:+$profiles,}upscaling"; ok "upscaling por IA ligado" ;;
  0) env_set COMPOSE_PROFILES "$profiles"; info "upscaling por IA desligado"
     docker rm -f ad-search-upscaler >/dev/null 2>&1 || true ;;
esac

if [[ "$(env_get COMPOSE_PROFILES)" == *upscaling* ]]; then
  if [[ "$(env_get COMPOSE_FILE)" == *gpu* ]]; then
    if [ -z "$RTX" ] && [ -z "$(env_get UPSCALE_RTX_VSR)" ]; then
      confirm "Instalar o RTX Video Super Resolution? (pacote proprietário da NVIDIA, sujeito à licença dela)" && RTX=1
    fi
    if [ -z "$SEEDVR" ] && [ -z "$(env_get UPSCALE_SEEDVR2)" ] && [ "$(vram_mb || echo 0)" -ge 11000 ] 2>/dev/null; then
      confirm "Instalar o SeedVR2? (melhor qualidade, lento; baixa vários GB de modelo)" && SEEDVR=1
    fi
  elif [ "$RTX" = 1 ] || [ "$SEEDVR" = 1 ]; then
    warn "RTX Video Super Resolution e SeedVR2 precisam de um perfil NVIDIA (--preset nvidia-...): não vão aparecer"
  fi
fi
[ -z "$RTX" ] || env_set UPSCALE_RTX_VSR "$RTX"
[ -z "$SEEDVR" ] || env_set UPSCALE_SEEDVR2 "$SEEDVR"
if [ "$RTX" = 1 ]; then
  driver="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1 || true)"
  if [ -n "$driver" ] && [ "$(printf '%s\n570.190\n' "$driver" | sort -V | head -n1)" != "570.190" ]; then
    warn "o RTX Video Super Resolution pede driver 570.190 ou mais novo (instalado: $driver)"
  fi
  if ! ldconfig -p 2>/dev/null | grep -q libnvidia-ngx; then
    warn "falta a libnvidia-ngx (drivers 'headless' não a trazem): sem ela o RTX VSR não aparece. No Ubuntu: sudo apt install libnvidia-gl-<versão do driver> e suba o upscaler de novo"
  fi
fi

# A imagem do upscaler com CUDA é grande; disco cheio no meio da construção derruba o que já está no ar.
if [[ "$(env_get COMPOSE_PROFILES)" == *upscaling* && "$(env_get COMPOSE_FILE)" == *gpu* ]] \
   && ! docker image inspect "$(basename "$ROOT" | tr '[:upper:]' '[:lower:]')-upscaler" >/dev/null 2>&1; then
  dir="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)"
  free="$(df -Pk "${dir:-/}" 2>/dev/null | awk 'NR==2 {print int($4 / 1048576)}' || true)"
  if [[ "$free" =~ ^[0-9]+$ ]] && [ "$free" -lt 35 ]; then
    warn "a imagem do upscaler para NVIDIA pede cerca de 35 GB livres para construir; há $free GB"
    [ "$START" = 0 ] || confirm "Construir mesmo assim?" \
      || die "nada foi construído: libere espaço ou rode com --no-upscaling"
  fi
fi

# ── Imagens da Área criativa ─────────────────────────────────────────────────────
if [[ "$(env_get COMPOSE_FILE)" == *gpu* ]]; then
  if [ -z "$IMAGEGEN" ] && [[ "$(env_get COMPOSE_PROFILES)" != *imagegen* ]] && [ "$(vram_mb || echo 0)" -ge 11000 ] 2>/dev/null; then
    confirm "Ligar a geração de imagens (Área criativa)? (cerca de 45 GB entre imagem e modelos)" && IMAGEGEN=1
  fi
elif [ "$IMAGEGEN" = 1 ]; then
  warn "a geração de imagens precisa de placa NVIDIA (--preset nvidia-...): não foi ligada"; IMAGEGEN=0
fi
others="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e imagegen -e '' | paste -sd, - || true)"
case "${IMAGEGEN:-}" in
  1) env_set COMPOSE_PROFILES "${others:+$others,}imagegen"; ok "geração de imagens ligada" ;;
  0) env_set COMPOSE_PROFILES "$others"; docker rm -f ad-search-imagegen >/dev/null 2>&1 || true ;;
esac

# ── Narração dos vídeos criados (roda na CPU) ────────────────────────────────
if [ -z "$TTS" ] && [[ "$(env_get COMPOSE_PROFILES)" != *tts* ]]; then
  confirm "Ligar a narração de vídeos e audiolivros (Área criativa)? (imagem de cerca de 1 GB)" && TTS=1
fi
others="$(env_get COMPOSE_PROFILES | tr ',' '\n' | grep -vx -e tts -e '' | paste -sd, - || true)"
case "${TTS:-}" in
  1) env_set COMPOSE_PROFILES "${others:+$others,}tts"; ok "narração ligada" ;;
  0) env_set COMPOSE_PROFILES "$others"; docker rm -f ad-search-tts >/dev/null 2>&1 || true ;;
esac

[ "$START" = 1 ] || { info "pronto. Para subir: docker compose up -d --build"; exit 0; }

# ── Subir e baixar modelos ───────────────────────────────────────────────────
info "construindo e subindo os containers (a primeira vez demora)"
docker compose up -d --build

if [[ "$(env_get COMPOSE_PROFILES)" == *imagegen* ]]; then
  info "baixando os modelos de imagem (vários GB; se cair, rode de novo que continua)"
  docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b \
    || warn "modelos de imagem incompletos: docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b"
fi

models="$( { env_get OLLAMA_MODEL; env_get OLLAMA_TRANSLATE_MODEL; env_get OLLAMA_CHAT_MODEL; env_get OLLAMA_EMBED_MODEL; } | sed '/^$/d' | sort -u)"
for m in $models; do
  info "baixando o modelo $m"
  for try in 1 2 3 4 5 6; do
    docker exec ad-search-ollama ollama pull "$m" && break
    [ "$try" = 6 ] && warn "não consegui baixar $m: rode depois 'docker exec ad-search-ollama ollama pull $m'" || sleep 5
  done
done

# o IP da rota de saída; `hostname -I` pode começar por uma rede interna do Docker
ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n1 || true)"
ok "VidFind no ar: http://${ip:-localhost}:8080"
info "entre com o e-mail de administrador; em Admin > Configurações Globais confira os motores de upscaling"
