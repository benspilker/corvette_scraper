import argparse
import json
import time
from pathlib import Path
from typing import Any


def format_duration(seconds: float) -> str:
    total = int(max(0, seconds))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_eta(seconds: Any) -> str:
    if seconds is None:
        return "n/a"
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return "n/a"
    return format_duration(value)


def load_progress(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def print_snapshot(payload: dict[str, Any]) -> None:
    counters = payload.get("counters", {})
    rates = payload.get("rates", {})
    elapsed = payload.get("elapsed_seconds", 0)
    updated_at = payload.get("updated_at_utc", "")
    final = payload.get("final", False)
    finish_reason = payload.get("finish_reason", "")
    eta = payload.get("eta_hint_seconds")

    line = (
        f"updated={updated_at} "
        f"elapsed={format_duration(float(elapsed or 0))} "
        f"responses={counters.get('responses_received', 0)} "
        f"items={counters.get('items_scraped', 0)} "
        f"pending_hint={counters.get('scheduler_pending_hint', 0)} "
        f"pages/min={rates.get('pages_per_minute', 0)} "
        f"items/min={rates.get('items_per_minute', 0)} "
        f"eta_hint={format_eta(eta)}"
    )
    print(line, flush=True)
    if final:
        print(f"crawl finished: reason={finish_reason}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Watch crawl_progress.json updates in real time.")
    parser.add_argument("--file", default="crawl_progress.json", help="Progress JSON path.")
    parser.add_argument("--interval", type=int, default=5, help="Poll interval in seconds.")
    parser.add_argument("--once", action="store_true", help="Print one snapshot and exit.")
    args = parser.parse_args()

    path = Path(args.file)
    interval = max(1, args.interval)
    last_updated = ""

    while True:
        payload = load_progress(path)
        if payload:
            updated = str(payload.get("updated_at_utc", ""))
            if updated != last_updated:
                print_snapshot(payload)
                last_updated = updated
                if payload.get("final", False):
                    break
            if args.once:
                break
        else:
            print(f"waiting for progress file: {path}", flush=True)
            if args.once:
                break
        time.sleep(interval)


if __name__ == "__main__":
    main()
