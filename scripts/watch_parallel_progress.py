import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def format_duration(seconds: float | int) -> str:
    total = int(max(0, float(seconds)))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def summarize(manifest: dict[str, Any]) -> dict[str, Any]:
    shards = manifest.get("shards", [])
    total_shards = len(shards)
    completed_shards = 0
    with_progress = 0

    counters = {
        "responses_received": 0,
        "items_scraped": 0,
        "scheduler_enqueued": 0,
        "scheduler_dequeued": 0,
        "scheduler_pending_hint": 0,
    }
    rates = {
        "pages_per_minute": 0.0,
        "items_per_minute": 0.0,
    }
    latest_update: datetime | None = None
    shard_summaries: list[dict[str, Any]] = []

    for shard in shards:
        index = int(shard.get("index", -1))
        progress_file = Path(str(shard.get("progress_file", "")))
        payload = load_json(progress_file)
        if not payload:
            shard_summaries.append(
                {
                    "index": index,
                    "status": "no-progress",
                    "items_scraped": 0,
                    "pending_hint": 0,
                    "percent": 0.0,
                }
            )
            continue

        with_progress += 1
        if payload.get("final", False):
            completed_shards += 1

        updated_at_utc = str(payload.get("updated_at_utc", ""))
        try:
            updated_at = datetime.fromisoformat(updated_at_utc)
        except ValueError:
            updated_at = None
        if updated_at and (latest_update is None or updated_at > latest_update):
            latest_update = updated_at

        c = payload.get("counters", {})
        r = payload.get("rates", {})
        for key in counters:
            counters[key] += int(c.get(key, 0) or 0)
        rates["pages_per_minute"] += float(r.get("pages_per_minute", 0) or 0)
        rates["items_per_minute"] += float(r.get("items_per_minute", 0) or 0)

        enqueued = int(c.get("scheduler_enqueued", 0) or 0)
        dequeued = int(c.get("scheduler_dequeued", 0) or 0)
        percent = (dequeued / enqueued * 100.0) if enqueued > 0 else 0.0
        status = "final" if payload.get("final", False) else "running"
        shard_summaries.append(
            {
                "index": index,
                "status": status,
                "items_scraped": int(c.get("items_scraped", 0) or 0),
                "pending_hint": int(c.get("scheduler_pending_hint", 0) or 0),
                "percent": round(percent, 1),
            }
        )

    enqueued_total = counters["scheduler_enqueued"]
    dequeued_total = counters["scheduler_dequeued"]
    aggregate_percent = (dequeued_total / enqueued_total * 100.0) if enqueued_total > 0 else 0.0

    pages_per_minute = rates["pages_per_minute"]
    pending = counters["scheduler_pending_hint"]
    eta_seconds: float | None = None
    if pages_per_minute > 0 and pending > 0:
        eta_seconds = pending / (pages_per_minute / 60.0)

    return {
        "total_shards": total_shards,
        "completed_shards": completed_shards,
        "with_progress": with_progress,
        "latest_update": latest_update.isoformat() if latest_update else "",
        "counters": counters,
        "rates": {
            "pages_per_minute": round(rates["pages_per_minute"], 2),
            "items_per_minute": round(rates["items_per_minute"], 2),
        },
        "aggregate_percent": round(aggregate_percent, 1),
        "eta_seconds": round(eta_seconds, 2) if eta_seconds is not None else None,
        "shards": sorted(shard_summaries, key=lambda row: row["index"]),
    }


def print_summary(summary: dict[str, Any], details: bool) -> None:
    now = datetime.now(timezone.utc).isoformat()
    counters = summary["counters"]
    rates = summary["rates"]
    eta_seconds = summary.get("eta_seconds")
    eta_text = "n/a" if eta_seconds is None else format_duration(float(eta_seconds))

    print(
        " ".join(
            [
                f"now={now}",
                f"latest_progress={summary.get('latest_update', '')}",
                f"shards={summary['completed_shards']}/{summary['total_shards']} completed",
                f"with_progress={summary['with_progress']}",
                f"responses={counters['responses_received']}",
                f"items={counters['items_scraped']}",
                f"pending={counters['scheduler_pending_hint']}",
                f"pages/min={rates['pages_per_minute']}",
                f"items/min={rates['items_per_minute']}",
                f"percent={summary['aggregate_percent']}%",
                f"eta={eta_text}",
            ]
        ),
        flush=True,
    )

    if details:
        for shard in summary["shards"]:
            print(
                f"  shard={shard['index']:02d} status={shard['status']} "
                f"items={shard['items_scraped']} pending={shard['pending_hint']} pct={shard['percent']}%",
                flush=True,
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Watch aggregate progress for a parallel crawl manifest.")
    parser.add_argument(
        "--manifest",
        default="parallel_run/parallel_manifest.json",
        help="Path to parallel manifest JSON generated by parallel_pipeline.py",
    )
    parser.add_argument("--interval", type=int, default=10, help="Polling interval seconds.")
    parser.add_argument("--once", action="store_true", help="Print one snapshot and exit.")
    parser.add_argument("--details", action="store_true", help="Print per-shard detail rows.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest_path = Path(args.manifest)
    interval = max(1, int(args.interval))
    last_marker = ""

    while True:
        manifest = load_json(manifest_path)
        if not manifest:
            print(f"waiting for manifest: {manifest_path}", flush=True)
            if args.once:
                return
            time.sleep(interval)
            continue

        summary = summarize(manifest)
        marker = json.dumps(
            {
                "latest_update": summary.get("latest_update", ""),
                "items": summary.get("counters", {}).get("items_scraped", 0),
                "pending": summary.get("counters", {}).get("scheduler_pending_hint", 0),
                "percent": summary.get("aggregate_percent", 0),
                "completed_shards": summary.get("completed_shards", 0),
            },
            sort_keys=True,
        )
        if marker != last_marker:
            print_summary(summary, details=args.details)
            last_marker = marker

        if args.once:
            return

        if summary.get("total_shards", 0) > 0 and summary.get("completed_shards", 0) == summary.get("total_shards", 0):
            return

        time.sleep(interval)


if __name__ == "__main__":
    main()
