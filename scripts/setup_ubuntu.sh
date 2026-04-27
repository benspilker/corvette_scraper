#!/usr/bin/env bash
set -euo pipefail

# This script prepares an Ubuntu/WSL machine to run the scraper.
# It installs system dependencies, creates a virtualenv, installs Python deps,
# and installs Playwright Chromium.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="$ROOT_DIR/.venv"

log() {
  printf '[setup] %s\n' "$*"
}

usage() {
  cat <<'EOF'
Usage:
  scripts/setup_ubuntu.sh [--skip-apt] [--venv-dir PATH]

Options:
  --skip-apt       Skip apt-get install (useful when deps already exist).
  --venv-dir PATH  Override venv directory (default: .venv in repo root).
  -h, --help       Show this help text.
EOF
}

SKIP_APT=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-apt)
      SKIP_APT=1
      shift
      ;;
    --venv-dir)
      VENV_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage
      exit 1
      ;;
  esac
done

install_system_packages() {
  log "Installing Ubuntu system packages for Playwright + xvfb."
  sudo apt-get update
  sudo apt-get install -y \
    python3 \
    python3-venv \
    python3-pip \
    xvfb \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libdrm2 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpangocairo-1.0-0 \
    libgtk-3-0 \
    libxshmfence1 \
    fonts-liberation \
    ca-certificates
}

create_venv_and_install_deps() {
  log "Creating virtualenv at $VENV_DIR."
  python3 -m venv "$VENV_DIR"
  # shellcheck disable=SC1091
  source "$VENV_DIR/bin/activate"

  log "Upgrading pip and installing Python requirements."
  python -m pip install --upgrade pip
  python -m pip install -r "$ROOT_DIR/requirements.txt"

  log "Installing Playwright Chromium browser binary."
  python -m playwright install chromium
}

main() {
  if [[ "$SKIP_APT" -eq 0 ]]; then
    install_system_packages
  else
    log "Skipping apt package install (--skip-apt)."
  fi
  create_venv_and_install_deps
  log "Setup complete."
}

main
