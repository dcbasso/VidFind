#!/usr/bin/env bash
# Prepara um servidor Debian 12/13 ou Ubuntu 22.04+ (amd64) para o VidFind usar a
# GPU NVIDIA: driver, bibliotecas de vídeo (NVENC/NVDEC) e NVIDIA Container Toolkit.
# Rode no servidor (ou na VM) que tem a placa e o Docker, não no host Proxmox.
#
#   scripts/install-nvidia.sh --check        só mostra o que falta; não muda nada
#   sudo scripts/install-nvidia.sh           instala o que falta, perguntando antes
#   sudo scripts/install-nvidia.sh -y        idem, sem perguntar
#
# Regras: não troca um driver que já funciona; antes de instalar as bibliotecas,
# simula e para se o apt quiser atualizar ou remover algo; não instala o Docker.
# Ver docs/GPU.md.
set -euo pipefail
export LC_ALL=C

CHECK=0; YES=0
APT_DIR="${APT_DIR:-/etc/apt}"   # alterado só nos testes
TOOLKIT_URL="https://nvidia.github.io/libnvidia-container"
CDI_SPEC="${CDI_SPEC:-/var/run/cdi/nvidia.yaml}"
TOOLKIT_KEY="/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"

die()  { echo "❌ $*" >&2; exit 1; }
info() { echo "• $*"; }
ok()   { echo "✅ $*"; }
warn() { echo "⚠️  $*"; }

confirm() {
  [ "$YES" = 1 ] && return 0
  local ans=""
  read -r -p "$1 [s/N] " ans || true
  [[ "$ans" =~ ^[sSyY]$ ]]
}

driver_version() {
  local v
  v="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1)" || return 0
  if [[ "$v" =~ ^[0-9]+(\.[0-9]+)+$ ]]; then echo "$v"; fi
}

has_lib() { [[ "$(ldconfig -p)" == *"$1"* ]]; }

candidate() { apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ && $2 != "(none)" {print $2}'; }

# Pacote de vídeo que acompanha o driver instalado, a partir do dono da libcuda:
#   Ubuntu: libnvidia-compute-620-server → libnvidia-encode-620-server
#   Debian: libcuda1                     → libnvidia-encode1
encode_package() {
  local owners
  owners="$(dpkg -S 'libcuda.so.*' 2>/dev/null || true)"
  if [[ "$owners" =~ libnvidia-compute-([0-9]+(-server)?): ]]; then
    echo "libnvidia-encode-${BASH_REMATCH[1]}"
  elif [[ "$owners" =~ (^|$'\n')libcuda1: ]]; then
    echo "libnvidia-encode1"
  fi
}

# Os pacotes NVIDIA do Debian ficam em contrib/non-free. Acrescenta às linhas
# "main" existentes (formatos .list e .sources), com backup ao lado.
enable_debian_components() {
  local f new
  for f in "$APT_DIR/sources.list" "$APT_DIR"/sources.list.d/*.list "$APT_DIR"/sources.list.d/*.sources; do
    [ -f "$f" ] || continue
    grep -q 'debian\.org' "$f" || continue
    new="$(awk '
      function add(line,   n, i, p, have, c) {
        n = split("contrib non-free non-free-firmware", c, " ")
        split(line, p, /[ \t]+/)
        for (i in p) have[p[i]] = 1
        for (i = 1; i <= n; i++) if (!(c[i] in have)) line = line " " c[i]
        delete have
        return line
      }
      /^deb(-src)?[ \t].*debian\.org.*[ \t]main([ \t]|$)/ { print add($0); next }
      /^Components:.*[ \t]main([ \t]|$)/ { print add($0); next }
      { print }' "$f")"
    [ "$new" = "$(cat "$f")" ] && continue
    cp -p "$f" "$f.vidfind.bak"
    printf '%s\n' "$new" > "$f"
    info "Componentes contrib/non-free ativados em $f (backup: $f.vidfind.bak)"
  done
}

install_driver() {
  if [ -n "$(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'nvidia-kernel-*' 'nvidia-headless-*' 'nvidia-driver*' 'linux-modules-nvidia-*' 2>/dev/null | grep '^ii' || true)" ]; then
    die "Há um driver NVIDIA instalado, mas o nvidia-smi não funciona. Se acabou de instalar, reinicie. Senão, veja: dmesg | grep -i nvidia"
  fi
  if command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi 'secureboot enabled'; then
    warn "Secure Boot ligado: o módulo do driver pode ser recusado. Desligue na BIOS/UEFI ou assine o módulo."
  fi
  confirm "Instalar o driver NVIDIA? Será preciso reiniciar o servidor depois." || die "Cancelado."

  if [ "$ID" = ubuntu ]; then
    apt-get update
    apt-get install -y ubuntu-drivers-common "linux-headers-$(uname -r)"
    ubuntu-drivers install --gpgpu
    local branch
    branch="$(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'libnvidia-compute-*' 2>/dev/null \
      | sed -nE 's/^ii +libnvidia-compute-([0-9]+(-server)?)$/\1/p' | sort -V | tail -n1)"
    [ -n "$branch" ] || die "O ubuntu-drivers não instalou nenhum driver. Veja: ubuntu-drivers list --gpgpu"
    apt-get install -y "nvidia-utils-$branch" "libnvidia-encode-$branch"
  else
    enable_debian_components
    apt-get update
    [ -n "$(candidate nvidia-kernel-dkms)" ] || die "nvidia-kernel-dkms não encontrado. Ative contrib, non-free e non-free-firmware no apt."
    apt-get install -y "linux-headers-$(uname -r)"
    # Sem interface gráfica: só módulo do kernel, CUDA, nvidia-smi e vídeo.
    apt-get install -y nvidia-kernel-dkms nvidia-smi libcuda1 libnvidia-encode1 libnvcuvid1 nvidia-persistenced
  fi
  ok "Driver instalado. Reinicie o servidor e rode este script de novo para concluir."
  exit 0
}

install_encode() {
  local pkg="$1" driver="$2" cand sim
  apt-get update
  cand="$(candidate "$pkg")"
  [ -n "$cand" ] || die "Pacote $pkg não encontrado no apt."
  case "$cand" in
    "$driver"-*) ;;
    *) die "$pkg está na versão $cand, mas o driver é $driver. Atualize o driver, reinicie e rode de novo." ;;
  esac
  sim="$(apt-get install -s "$pkg=$cand")"
  grep -E '^(Inst|Remv)' <<<"$sim" || true
  if grep -qE '^Remv|^Inst [^ ]+ \[' <<<"$sim"; then
    die "O apt quer atualizar ou remover pacotes já instalados. Nada foi alterado."
  fi
  confirm "Instalar os pacotes acima?" || die "Cancelado."
  apt-get install -y "$pkg=$cand"
  ldconfig
  has_lib libnvidia-encode.so.1 || die "$pkg instalado, mas a biblioteca libnvidia-encode não apareceu."
  ok "Conversão de vídeo na GPU: $pkg $cand"
}

# O Docker monta nos containers só as bibliotecas desta lista, gerada quando o servidor liga.
# Uma biblioteca instalada depois fica de fora até a lista ser refeita.
cdi_stale() { [ -f "$CDI_SPEC" ] && ! grep -q 'libnvidia-encode' "$CDI_SPEC"; }

refresh_cdi() {
  if systemctl cat nvidia-cdi-refresh.service >/dev/null 2>&1; then
    systemctl restart nvidia-cdi-refresh.service
  else
    nvidia-ctk cdi generate --output="$CDI_SPEC"
  fi
  ! cdi_stale || die "A lista $CDI_SPEC foi refeita, mas continua sem a biblioteca libnvidia-encode."
  ok "Lista de bibliotecas da GPU para o Docker atualizada"
}

docker_has_nvidia() { [[ "$(docker info --format '{{json .Runtimes}}' 2>/dev/null)" == *'"nvidia"'* ]]; }

install_toolkit() {
  confirm "Instalar/configurar o NVIDIA Container Toolkit? O Docker será reiniciado, e os containers também." || die "Cancelado."
  if ! command -v nvidia-ctk >/dev/null; then
    apt-get update
    apt-get install -y ca-certificates curl gnupg
    if [ -z "$(candidate nvidia-container-toolkit)" ]; then
      curl -fsSL "$TOOLKIT_URL/gpgkey" | gpg --dearmor --yes -o "$TOOLKIT_KEY"
      echo "deb [signed-by=$TOOLKIT_KEY] $TOOLKIT_URL/stable/deb/\$(ARCH) /" \
        > "$APT_DIR/sources.list.d/nvidia-container-toolkit.list"
      apt-get update
    fi
    apt-get install -y nvidia-container-toolkit
  fi
  nvidia-ctk runtime configure --runtime=docker
  systemctl restart docker
  docker_has_nvidia || die "O Docker reiniciou, mas não reconheceu o runtime nvidia. Veja: docker info"
  ok "Docker com acesso à GPU"
}

main() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --check) CHECK=1 ;;
      -y|--yes) YES=1 ;;
      -h|--help) echo "uso: install-nvidia.sh [--check] [-y]"; exit 0 ;;
      *) die "Opção desconhecida: $1 (use --check, -y ou --help)" ;;
    esac
    shift
  done

  # shellcheck disable=SC1091
  . /etc/os-release
  case "$ID" in debian|ubuntu) ;; *) die "Sistema não suportado: ${PRETTY_NAME:-$ID}. Só Debian e Ubuntu." ;; esac
  [ "$(dpkg --print-architecture)" = amd64 ] || die "Só amd64 é suportado."
  [ "$CHECK" = 1 ] || [ "$(id -u)" = 0 ] || die "Rode com sudo, ou use --check para só consultar."
  info "Sistema: $PRETTY_NAME"

  # 0x10de = NVIDIA; classe 0x03 = vídeo
  local d found=0 missing=0 driver pkg
  for d in /sys/bus/pci/devices/*; do
    [ -r "$d/vendor" ] && [ "$(cat "$d/vendor")" = 0x10de ] && [[ "$(cat "$d/class")" == 0x03* ]] && found=1
  done
  [ "$found" = 1 ] || die "Nenhuma placa NVIDIA encontrada. Em VM, confira o repasse da placa (PCI passthrough)."

  # 1. Driver
  driver="$(driver_version)"
  if [ -n "$driver" ]; then
    ok "Driver $driver ($(nvidia-smi --query-gpu=name --format=csv,noheader | head -n1))"
  elif [ "$CHECK" = 1 ]; then
    warn "Driver: ausente ou sem funcionar"; missing=1
  else
    install_driver
  fi

  # 2. Bibliotecas de vídeo
  if has_lib libnvidia-encode.so.1; then
    ok "Biblioteca de conversão de vídeo (NVENC)"
  elif [ -n "$driver" ]; then
    pkg="$(encode_package)"
    if [ "$CHECK" = 1 ]; then
      warn "Biblioteca de conversão de vídeo: falta ${pkg:-libnvidia-encode}"; missing=1
    elif [ -n "$pkg" ]; then
      install_encode "$pkg" "$driver"
    else
      die "O driver não veio do apt. Reinstale-o pelo mesmo método, incluindo a biblioteca libnvidia-encode."
    fi
  fi

  # 3. Docker + NVIDIA Container Toolkit
  if ! command -v docker >/dev/null; then
    warn "Docker não instalado. Siga https://docs.docker.com/engine/install/$ID/ e rode este script de novo."; missing=1
  elif ! docker info >/dev/null 2>&1; then
    warn "Sem acesso ao Docker: serviço parado ou usuário sem permissão."; missing=1
  elif docker_has_nvidia; then
    ok "Docker com acesso à GPU"
  elif [ "$CHECK" = 1 ]; then
    warn "NVIDIA Container Toolkit: falta instalar ou configurar no Docker"; missing=1
  else
    install_toolkit
  fi

  # 4. Lista de bibliotecas que o Docker repassa aos containers
  if has_lib libnvidia-encode.so.1 && cdi_stale; then
    if [ "$CHECK" = 1 ]; then
      warn "Lista de bibliotecas da GPU para o Docker: desatualizada (sem NVENC)"; missing=1
    else
      refresh_cdi
    fi
  fi

  if [ "$missing" = 1 ]; then
    [ "$CHECK" = 1 ] && info "Para instalar: sudo scripts/install-nvidia.sh"
    exit 1
  fi
  ok "Servidor pronto. Na pasta do VidFind, com docker-compose.gpu.yml ativo no COMPOSE_FILE:"
  echo "   docker compose up -d --force-recreate indexer"
}

if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then main "$@"; fi
