#!/usr/bin/env bash
set -euo pipefail

# Unified monitor for long-running inventory crawls.
# Shows:
# - progress snapshot from watch_progress.py
# - JSONL/CSV row counts
# - latest crawl log lines

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
WATCH_SCRIPT="$ROOT_DIR/scripts/watch_progress.py"
PIPELINE_SCRIPT="$ROOT_DIR/scripts/inventory_pipeline.py"
PROGRESS_FILE="crawl_progress.json"
JSONL_PATH="parts_full.jl"
CSV_PATH="parts_full.csv"
DEDUP_CSV_PATH="parts_full_dedup.csv"
LOG_FILE="$ROOT_DIR/inventory_xvfb.log"
INTERVAL=5
TAIL_LINES=20
CLEAR_SCREEN=true
CHECKIN_CSV_PATH=""
CHECKIN_DEDUP_CSV_PATH=""
CHECKIN_EVERY_LOOPS=6
LOOP_COUNT=0

usage() {
  cat <<'EOF'
Usage:
  scripts/monitor_full_crawl.sh [options]

Options:
  --python-bin PATH       Python executable used to run watch_progress.py
  --watch-script PATH     Path to watch_progress.py
  --progress-file PATH    Progress JSON path (default: crawl_progress.json)
  --jsonl-path PATH       JSONL output path (default: parts_full.jl)
  --csv-path PATH         CSV output path (default: parts_full.csv)
  --dedup-csv-path PATH   Dedup CSV output path (default: parts_full_dedup.csv)
  --log-file PATH         Crawl log path (default: inventory_xvfb.log)
  --checkin-csv-path PATH Write in-progress CSV snapshot to this path
  --checkin-dedup-csv-path PATH
                         Optional in-progress dedup CSV snapshot path
  --checkin-every N       Snapshot every N refresh loops (default: 6)
  --interval SEC          Refresh interval in seconds (default: 5)
  --tail-lines N          Number of log lines to show (default: 20)
  --no-clear              Do not clear the terminal on each refresh
  -h, --help              Show help

Examples:
  # Monitor local default outputs:
  scripts/monitor_full_crawl.sh

  # Monitor WSL /tmp outputs from a detached crawl:
  scripts/monitor_full_crawl.sh \
    --python-bin /tmp/ccscraper-venv-test/bin/python \
    --progress-file /tmp/full_inventory_bg2_progress.json \
    --jsonl-path /tmp/full_inventory_bg2.jl \
    --csv-path /tmp/full_inventory_bg2.csv \
    --dedup-csv-path /tmp/full_inventory_bg2_dedup.csv \
    --log-file /tmp/full_inventory_bg2.log \
    --interval 5

  # Write in-progress check-in CSV snapshots to the repo:
  scripts/monitor_full_crawl.sh \
    --python-bin /tmp/ccscraper-venv-test/bin/python \
    --jsonl-path /tmp/full_inventory_bg2.jl \
    --checkin-csv-path /mnt/c/Users/bspilker/repos/CC-Scraper/checkins/full_inventory_bg2_inprogress.csv \
    --checkin-dedup-csv-path /mnt/c/Users/bspilker/repos/CC-Scraper/checkins/full_inventory_bg2_inprogress_dedup.csv \
    --checkin-every 6
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --python-bin)
        PYTHON_BIN="$2"
        shift 2
        ;;
      --watch-script)
        WATCH_SCRIPT="$2"
        shift 2
        ;;
      --progress-file)
        PROGRESS_FILE="$2"
        shift 2
        ;;
      --jsonl-path)
        JSONL_PATH="$2"
        shift 2
        ;;
      --csv-path)
        CSV_PATH="$2"
        shift 2
        ;;
      --dedup-csv-path)
        DEDUP_CSV_PATH="$2"
        shift 2
        ;;
      --log-file)
        LOG_FILE="$2"
        shift 2
        ;;
      --checkin-csv-path)
        CHECKIN_CSV_PATH="$2"
        shift 2
        ;;
      --checkin-dedup-csv-path)
        CHECKIN_DEDUP_CSV_PATH="$2"
        shift 2
        ;;
      --checkin-every)
        CHECKIN_EVERY_LOOPS="$2"
        shift 2
        ;;
      --interval)
        INTERVAL="$2"
        shift 2
        ;;
      --tail-lines)
        TAIL_LINES="$2"
        shift 2
        ;;
      --no-clear)
        CLEAR_SCREEN=false
        shift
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
}

validate() {
  if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "Python executable not found: $PYTHON_BIN" >&2
    exit 1
  fi
  if [[ ! -f "$WATCH_SCRIPT" ]]; then
    echo "watch_progress.py not found: $WATCH_SCRIPT" >&2
    exit 1
  fi
  if [[ ! -f "$PIPELINE_SCRIPT" ]]; then
    echo "inventory_pipeline.py not found: $PIPELINE_SCRIPT" >&2
    exit 1
  fi
  if ! [[ "$INTERVAL" =~ ^[0-9]+$ ]] || [[ "$INTERVAL" -lt 1 ]]; then
    echo "--interval must be a positive integer" >&2
    exit 1
  fi
  if ! [[ "$TAIL_LINES" =~ ^[0-9]+$ ]] || [[ "$TAIL_LINES" -lt 1 ]]; then
    echo "--tail-lines must be a positive integer" >&2
    exit 1
  fi
  if ! [[ "$CHECKIN_EVERY_LOOPS" =~ ^[0-9]+$ ]] || [[ "$CHECKIN_EVERY_LOOPS" -lt 1 ]]; then
    echo "--checkin-every must be a positive integer" >&2
    exit 1
  fi
  if [[ -n "$CHECKIN_DEDUP_CSV_PATH" && -z "$CHECKIN_CSV_PATH" ]]; then
    echo "--checkin-dedup-csv-path requires --checkin-csv-path" >&2
    exit 1
  fi
}

print_file_stats() {
  local label="$1"
  local path="$2"
  if [[ -f "$path" ]]; then
    local rows size
    rows=$(wc -l < "$path" 2>/dev/null || echo 0)
    size=$(du -h "$path" 2>/dev/null | awk '{print $1}')
    printf '%s: rows=%s size=%s path=%s\n' "$label" "$rows" "${size:-n/a}" "$path"
  else
    printf '%s: file not found: %s\n' "$label" "$path"
  fi
}

print_progress() {
  if [[ -f "$PROGRESS_FILE" ]]; then
    "$PYTHON_BIN" "$WATCH_SCRIPT" --file "$PROGRESS_FILE" --once || true
  else
    echo "waiting for progress file: $PROGRESS_FILE"
  fi
}

print_log_tail() {
  echo "log tail ($TAIL_LINES lines): $LOG_FILE"
  if [[ -f "$LOG_FILE" ]]; then
    tail -n "$TAIL_LINES" "$LOG_FILE" || true
  else
    echo "log file not found"
  fi
}

run_checkin_export() {
  if [[ -z "$CHECKIN_CSV_PATH" ]]; then
    return
  fi

  local csv_tmp dedup_tmp
  csv_tmp="${CHECKIN_CSV_PATH}.tmp"
  dedup_tmp=""

  mkdir -p "$(dirname "$CHECKIN_CSV_PATH")"
  if [[ -n "$CHECKIN_DEDUP_CSV_PATH" ]]; then
    mkdir -p "$(dirname "$CHECKIN_DEDUP_CSV_PATH")"
    dedup_tmp="${CHECKIN_DEDUP_CSV_PATH}.tmp"
  fi

  local cmd
  cmd=("$PYTHON_BIN" "$PIPELINE_SCRIPT" "--skip-crawl" "--jsonl-path" "$JSONL_PATH" "--csv-path" "$csv_tmp")
  if [[ -n "$CHECKIN_DEDUP_CSV_PATH" ]]; then
    cmd+=("--dedup-csv-path" "$dedup_tmp")
  else
    cmd+=("--skip-dedup")
  fi

  if "${cmd[@]}" >/dev/null 2>&1; then
    mv -f "$csv_tmp" "$CHECKIN_CSV_PATH"
    local csv_rows
    csv_rows=$(wc -l < "$CHECKIN_CSV_PATH" 2>/dev/null || echo 0)
    echo "checkin_csv: rows=$csv_rows path=$CHECKIN_CSV_PATH"

    if [[ -n "$CHECKIN_DEDUP_CSV_PATH" && -f "$dedup_tmp" ]]; then
      mv -f "$dedup_tmp" "$CHECKIN_DEDUP_CSV_PATH"
      local dedup_rows
      dedup_rows=$(wc -l < "$CHECKIN_DEDUP_CSV_PATH" 2>/dev/null || echo 0)
      echo "checkin_dedup_csv: rows=$dedup_rows path=$CHECKIN_DEDUP_CSV_PATH"
    fi
  else
    rm -f "$csv_tmp"
    [[ -n "$dedup_tmp" ]] && rm -f "$dedup_tmp"
    echo "checkin_csv: snapshot export failed"
  fi
}

main() {
  parse_args "$@"
  validate

  while true; do
    LOOP_COUNT=$((LOOP_COUNT + 1))
    if [[ "$CLEAR_SCREEN" == true ]]; then
      clear || true
    fi
    echo "=== Crawl Monitor ==="
    echo "timestamp_utc=$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
    echo

    print_progress
    echo
    print_file_stats "jsonl" "$JSONL_PATH"
    print_file_stats "csv" "$CSV_PATH"
    print_file_stats "dedup_csv" "$DEDUP_CSV_PATH"
    echo

    if [[ -n "$CHECKIN_CSV_PATH" ]]; then
      if (( LOOP_COUNT == 1 || LOOP_COUNT % CHECKIN_EVERY_LOOPS == 0 )); then
        run_checkin_export
      else
        local remaining
        remaining=$((CHECKIN_EVERY_LOOPS - (LOOP_COUNT % CHECKIN_EVERY_LOOPS)))
        echo "checkin_csv: next export in $remaining refresh cycle(s)"
      fi
      echo
    fi

    print_log_tail
    echo
    echo "refreshing in ${INTERVAL}s (Ctrl+C to stop)"
    sleep "$INTERVAL"
  done
}

main "$@"
