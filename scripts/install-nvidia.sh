#!/usr/bin/env bash
# Prepares a Debian 12/13 or Ubuntu 22.04+ (amd64) server so VidFind can use the
# NVIDIA GPU: driver, video libraries (NVENC/NVDEC) and NVIDIA Container Toolkit.
# Run it on the server (or VM) that has the card and Docker, not on the Proxmox host.
#
#   scripts/install-nvidia.sh --check        only shows what is missing; changes nothing
#   sudo scripts/install-nvidia.sh           installs what is missing, asking first
#   sudo scripts/install-nvidia.sh -y        same, without asking
#
# Rules: does not replace a driver that already works; before installing the libraries,
# it simulates and stops if apt wants to upgrade or remove something; does not install Docker.
# See docs/GPU.md.
set -euo pipefail
export LC_ALL=C

CHECK=0; YES=0
APT_DIR="${APT_DIR:-/etc/apt}"   # changed only in tests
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
  read -r -p "$1 [y/N] " ans || true
  [[ "$ans" =~ ^[sSyY]$ ]]
}

driver_version() {
  local v
  v="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1)" || return 0
  if [[ "$v" =~ ^[0-9]+(\.[0-9]+)+$ ]]; then echo "$v"; fi
}

has_lib() { [[ "$(ldconfig -p)" == *"$1"* ]]; }

candidate() { apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ && $2 != "(none)" {print $2}'; }

# Video package that goes with the installed driver, taken from the owner of libcuda:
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

# Debian's NVIDIA packages live in contrib/non-free. Adds them to the existing
# "main" lines (.list and .sources formats), with a backup alongside.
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
    info "contrib/non-free components enabled in $f (backup: $f.vidfind.bak)"
  done
}

install_driver() {
  if [ -n "$(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'nvidia-kernel-*' 'nvidia-headless-*' 'nvidia-driver*' 'linux-modules-nvidia-*' 2>/dev/null | grep '^ii' || true)" ]; then
    die "An NVIDIA driver is installed, but nvidia-smi does not work. If you just installed it, reboot. Otherwise see: dmesg | grep -i nvidia"
  fi
  if command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi 'secureboot enabled'; then
    warn "Secure Boot is on: the driver module may be rejected. Turn it off in the BIOS/UEFI or sign the module."
  fi
  confirm "Install the NVIDIA driver? The server will need a reboot afterwards." || die "Canceled."

  if [ "$ID" = ubuntu ]; then
    apt-get update
    apt-get install -y ubuntu-drivers-common "linux-headers-$(uname -r)"
    ubuntu-drivers install --gpgpu
    local branch
    branch="$(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'libnvidia-compute-*' 2>/dev/null \
      | sed -nE 's/^ii +libnvidia-compute-([0-9]+(-server)?)$/\1/p' | sort -V | tail -n1)"
    [ -n "$branch" ] || die "ubuntu-drivers did not install any driver. See: ubuntu-drivers list --gpgpu"
    apt-get install -y "nvidia-utils-$branch" "libnvidia-encode-$branch"
  else
    enable_debian_components
    apt-get update
    [ -n "$(candidate nvidia-kernel-dkms)" ] || die "nvidia-kernel-dkms not found. Enable contrib, non-free and non-free-firmware in apt."
    apt-get install -y "linux-headers-$(uname -r)"
    # No graphical interface: only the kernel module, CUDA, nvidia-smi and video.
    apt-get install -y nvidia-kernel-dkms nvidia-smi libcuda1 libnvidia-encode1 libnvcuvid1 nvidia-persistenced
  fi
  ok "Driver installed. Reboot the server and run this script again to finish."
  exit 0
}

install_encode() {
  local pkg="$1" driver="$2" cand sim
  apt-get update
  cand="$(candidate "$pkg")"
  [ -n "$cand" ] || die "Package $pkg not found in apt."
  case "$cand" in
    "$driver"-*) ;;
    *) die "$pkg is at version $cand, but the driver is $driver. Update the driver, reboot and run again." ;;
  esac
  sim="$(apt-get install -s "$pkg=$cand")"
  grep -E '^(Inst|Remv)' <<<"$sim" || true
  if grep -qE '^Remv|^Inst [^ ]+ \[' <<<"$sim"; then
    die "apt wants to upgrade or remove installed packages. Nothing was changed."
  fi
  confirm "Install the packages above?" || die "Canceled."
  apt-get install -y "$pkg=$cand"
  ldconfig
  has_lib libnvidia-encode.so.1 || die "$pkg installed, but the libnvidia-encode library did not show up."
  ok "Video conversion on the GPU: $pkg $cand"
}

# Docker mounts into containers only the libraries in this list, generated when the server boots.
# A library installed later stays out until the list is rebuilt.
cdi_stale() { [ -f "$CDI_SPEC" ] && ! grep -q 'libnvidia-encode' "$CDI_SPEC"; }

refresh_cdi() {
  if systemctl cat nvidia-cdi-refresh.service >/dev/null 2>&1; then
    systemctl restart nvidia-cdi-refresh.service
  else
    nvidia-ctk cdi generate --output="$CDI_SPEC"
  fi
  ! cdi_stale || die "The list $CDI_SPEC was rebuilt, but still lacks the libnvidia-encode library."
  ok "GPU library list for Docker updated"
}

docker_has_nvidia() { [[ "$(docker info --format '{{json .Runtimes}}' 2>/dev/null)" == *'"nvidia"'* ]]; }

install_toolkit() {
  confirm "Install/configure the NVIDIA Container Toolkit? Docker will restart, and so will the containers." || die "Canceled."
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
  docker_has_nvidia || die "Docker restarted, but did not recognize the nvidia runtime. See: docker info"
  ok "Docker has access to the GPU"
}

main() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --check) CHECK=1 ;;
      -y|--yes) YES=1 ;;
      -h|--help) echo "usage: install-nvidia.sh [--check] [-y]"; exit 0 ;;
      *) die "Unknown option: $1 (use --check, -y or --help)" ;;
    esac
    shift
  done

  # shellcheck disable=SC1091
  . /etc/os-release
  case "$ID" in debian|ubuntu) ;; *) die "Unsupported system: ${PRETTY_NAME:-$ID}. Debian and Ubuntu only." ;; esac
  [ "$(dpkg --print-architecture)" = amd64 ] || die "Only amd64 is supported."
  [ "$CHECK" = 1 ] || [ "$(id -u)" = 0 ] || die "Run with sudo, or use --check to only inspect."
  info "System: $PRETTY_NAME"

  # 0x10de = NVIDIA; class 0x03 = display
  local d found=0 missing=0 driver pkg
  for d in /sys/bus/pci/devices/*; do
    [ -r "$d/vendor" ] && [ "$(cat "$d/vendor")" = 0x10de ] && [[ "$(cat "$d/class")" == 0x03* ]] && found=1
  done
  [ "$found" = 1 ] || die "No NVIDIA card found. In a VM, check the card passthrough (PCI passthrough)."

  # 1. Driver
  driver="$(driver_version)"
  if [ -n "$driver" ]; then
    ok "Driver $driver ($(nvidia-smi --query-gpu=name --format=csv,noheader | head -n1))"
  elif [ "$CHECK" = 1 ]; then
    warn "Driver: missing or not working"; missing=1
  else
    install_driver
  fi

  # 2. Video libraries
  if has_lib libnvidia-encode.so.1; then
    ok "Video conversion library (NVENC)"
  elif [ -n "$driver" ]; then
    pkg="$(encode_package)"
    if [ "$CHECK" = 1 ]; then
      warn "Video conversion library: ${pkg:-libnvidia-encode} is missing"; missing=1
    elif [ -n "$pkg" ]; then
      install_encode "$pkg" "$driver"
    else
      die "The driver did not come from apt. Reinstall it the same way, including the libnvidia-encode library."
    fi
  fi

  # 3. Docker + NVIDIA Container Toolkit
  if ! command -v docker >/dev/null; then
    warn "Docker is not installed. Follow https://docs.docker.com/engine/install/$ID/ and run this script again."; missing=1
  elif ! docker info >/dev/null 2>&1; then
    warn "No access to Docker: service stopped or user without permission."; missing=1
  elif docker_has_nvidia; then
    ok "Docker has access to the GPU"
  elif [ "$CHECK" = 1 ]; then
    warn "NVIDIA Container Toolkit: needs to be installed or configured in Docker"; missing=1
  else
    install_toolkit
  fi

  # 4. List of libraries Docker passes to containers
  if has_lib libnvidia-encode.so.1 && cdi_stale; then
    if [ "$CHECK" = 1 ]; then
      warn "GPU library list for Docker: outdated (no NVENC)"; missing=1
    else
      refresh_cdi
    fi
  fi

  if [ "$missing" = 1 ]; then
    [ "$CHECK" = 1 ] && info "To install: sudo scripts/install-nvidia.sh"
    exit 1
  fi
  ok "Server ready. In the VidFind folder, with docker-compose.gpu.yml active in COMPOSE_FILE:"
  echo "   docker compose up -d --force-recreate indexer"
}

if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then main "$@"; fi
