#!/usr/bin/env bash
set -euo pipefail

# Linux/WSL runner for long inventory crawls.
# Modes:
# - headed: run with the current DISPLAY (good for WSL headed testing).
# - xvfb: run in a virtual display in the foreground.
# - xvfb-detached: run in a virtual display in the background for multi-day jobs.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

MODE="headed"
PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
SCRAPY_BIN=""
LOG_FILE="$ROOT_DIR/inventory_xvfb.log"
XVFB_SCREEN="1920x1080x24"
EXTRA_ARGS=()

log() {
  printf '[run] %s\n' "$*"
}

usage() {
  cat <<'EOF'
Usage:
  scripts/run_inventory_linux.sh [options] [-- <inventory_pipeline_args>]

Options:
  --mode MODE         headed | xvfb | xvfb-detached (default: headed)
  --python-bin PATH   Python executable to run inventory_pipeline.py
  --scrapy-bin PATH   Scrapy executable path passed to inventory_pipeline.py
  --log-file PATH     Log file for xvfb-detached mode
  --xvfb-screen WxHxD Xvfb screen spec (default: 1920x1080x24)
  -h, --help          Show help

Examples:
  # WSL headed test (requires DISPLAY/WSLg):
  scripts/run_inventory_linux.sh --mode headed -- --max-listing-pages 5000

  # Foreground xvfb run:
  scripts/run_inventory_linux.sh --mode xvfb -- --jobdir .scrapy/jobs/full_inventory_linux

  # Detached xvfb run for multi-day crawl:
  scripts/run_inventory_linux.sh --mode xvfb-detached --log-file logs/inventory.log -- --jobdir .scrapy/jobs/full_inventory_linux
EOF
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Missing required command: $1" >&2
    exit 1
  fi
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --mode)
        MODE="$2"
        shift 2
        ;;
      --python-bin)
        PYTHON_BIN="$2"
        shift 2
        ;;
      --scrapy-bin)
        SCRAPY_BIN="$2"
        shift 2
        ;;
      --log-file)
        LOG_FILE="$2"
        shift 2
        ;;
      --xvfb-screen)
        XVFB_SCREEN="$2"
        shift 2
        ;;
      --)
        shift
        EXTRA_ARGS=("$@")
        return
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        EXTRA_ARGS+=("$1")
        shift
        ;;
    esac
  done
}

build_cmd() {
  if [[ -z "$SCRAPY_BIN" ]]; then
    SCRAPY_BIN="$(dirname "$PYTHON_BIN")/scrapy"
  fi
  CMD=("$PYTHON_BIN" "$ROOT_DIR/scripts/inventory_pipeline.py")
  CMD+=("--scrapy-bin" "$SCRAPY_BIN")
  if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
    CMD+=("${EXTRA_ARGS[@]}")
  fi
}

run_headed() {
  if [[ -z "${DISPLAY:-}" ]]; then
    echo "DISPLAY is not set. For WSL headed mode, use WSLg or export DISPLAY first." >&2
    exit 1
  fi
  log "Running headed with DISPLAY=$DISPLAY"
  "${CMD[@]}"
}

run_xvfb_foreground() {
  require_cmd xvfb-run
  log "Running in xvfb foreground mode."
  xvfb-run -a -s "-screen 0 $XVFB_SCREEN" "${CMD[@]}"
}

run_xvfb_detached() {
  require_cmd xvfb-run
  mkdir -p "$(dirname "$LOG_FILE")"
  log "Starting detached xvfb run. Log: $LOG_FILE"
  nohup xvfb-run -a -s "-screen 0 $XVFB_SCREEN" "${CMD[@]}" >"$LOG_FILE" 2>&1 &
  PID=$!
  log "Detached PID: $PID"
  log "Follow logs: tail -f $LOG_FILE"
}

main() {
  parse_args "$@"
  require_cmd "$PYTHON_BIN"
  build_cmd

  case "$MODE" in
    headed)
      run_headed
      ;;
    xvfb)
      run_xvfb_foreground
      ;;
    xvfb-detached)
      run_xvfb_detached
      ;;
    *)
      echo "Invalid --mode: $MODE" >&2
      usage
      exit 1
      ;;
  esac
}

main "$@"
