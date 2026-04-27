import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scrapy import signals
from twisted.internet.task import LoopingCall


class ProgressExtension:
    def __init__(
        self,
        crawler,
        progress_file: str,
        progress_every_seconds: int,
        progress_enabled: bool,
    ):
        self.crawler = crawler
        self.progress_file = Path(progress_file)
        self.progress_every_seconds = max(5, int(progress_every_seconds))
        self.progress_enabled = bool(progress_enabled)
        self._started_at = time.time()
        self._loop: LoopingCall | None = None

    @classmethod
    def from_crawler(cls, crawler):
        ext = cls(
            crawler=crawler,
            progress_file=crawler.settings.get("PROGRESS_FILE", "crawl_progress.json"),
            progress_every_seconds=crawler.settings.getint("PROGRESS_EVERY_SECONDS", 30),
            progress_enabled=crawler.settings.getbool("PROGRESS_ENABLED", True),
        )
        crawler.signals.connect(ext.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(ext.spider_closed, signal=signals.spider_closed)
        return ext

    def spider_opened(self, spider):
        if not self.progress_enabled:
            return
        self.progress_file.parent.mkdir(parents=True, exist_ok=True)
        self._write_snapshot(spider=spider, final=False, finish_reason="")
        self._loop = LoopingCall(self._write_snapshot, spider, False, "")
        self._loop.start(self.progress_every_seconds, now=False)

    def spider_closed(self, spider, reason: str):
        if self._loop and self._loop.running:
            self._loop.stop()
        if self.progress_enabled:
            self._write_snapshot(spider=spider, final=True, finish_reason=reason)

    def _write_snapshot(self, spider, final: bool, finish_reason: str):
        stats = self.crawler.stats.get_stats() or {}
        elapsed_seconds = max(0.0, time.time() - self._started_at)

        response_count = int(stats.get("response_received_count", 0) or 0)
        item_count = int(stats.get("item_scraped_count", 0) or 0)
        enqueued = int(stats.get("scheduler/enqueued", 0) or 0)
        dequeued = int(stats.get("scheduler/dequeued", 0) or 0)
        pending = max(0, enqueued - dequeued)

        pages_per_second = (response_count / elapsed_seconds) if elapsed_seconds > 0 else 0.0
        items_per_second = (item_count / elapsed_seconds) if elapsed_seconds > 0 else 0.0
        pages_per_minute = pages_per_second * 60.0
        items_per_minute = items_per_second * 60.0

        eta_seconds: float | None = None
        if pages_per_second > 0 and pending > 0:
            eta_seconds = pending / pages_per_second

        payload: dict[str, Any] = {
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "final": final,
            "finish_reason": finish_reason if final else "",
            "elapsed_seconds": round(elapsed_seconds, 2),
            "counters": {
                "responses_received": response_count,
                "items_scraped": item_count,
                "scheduler_enqueued": enqueued,
                "scheduler_dequeued": dequeued,
                "scheduler_pending_hint": pending,
            },
            "rates": {
                "pages_per_minute": round(pages_per_minute, 2),
                "items_per_minute": round(items_per_minute, 2),
            },
            "eta_hint_seconds": round(eta_seconds, 2) if eta_seconds is not None else None,
            "spider_state": {
                "listing_urls_seen": len(getattr(spider, "seen_listing_urls", [])),
                "product_candidate_urls_seen": len(getattr(spider, "seen_product_urls", [])),
                "unique_output_keys": len(getattr(spider, "seen_output_keys", [])),
                "audit_missing_part_urls": len(getattr(spider, "audit_missing_rows_by_url", {})),
            },
        }
        self.progress_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
