# Architecture

## Overview

This package is a Scrapy + Playwright crawler for Corvette Central inventory.
It has two execution modes:

- Single pipeline: one crawler process, resumable with one `JOBDIR`.
- Parallel pipeline: multiple crawler processes (shards), each with its own `JOBDIR`.

## Main Components

- `cc_scraper/spiders/corvette_parts.py`
- `cc_scraper/extensions/progress.py`
- `scripts/inventory_pipeline.py`
- `scripts/parallel_pipeline.py`
- `scripts/watch_progress.py`
- `scripts/watch_parallel_progress.py`

## Spider Behavior

The spider:

- Starts from:
  - `https://www.corvettecentral.com/sitemap.xml`
  - `https://www.corvettecentral.com/`
- Normalizes and filters URLs to stay on-site.
- Parses sitemap XML and schedules candidate URLs.
- Detects product pages and extracts fields.
- Auto-clicks/removes cookie overlays in Playwright page methods.
- Exports only items with a valid `part_number`.

## Single Mode Flow

`scripts/inventory_pipeline.py` runs 3 stages:

1. Crawl to JSONL (`parts_full.jl` by default).
2. Convert JSONL to primary CSV (`parts_full.csv`).
3. Run second-pass dedupe/merge (`parts_full_dedup.csv`).

Resume behavior:

- Crawl resume is controlled by Scrapy `JOBDIR`.
- Re-run with the same `--jobdir` to continue interrupted crawls.

## Parallel Mode Flow

`scripts/parallel_pipeline.py` runs:

1. Build seed URL universe from sitemap and optional nav seeds.
2. Partition URLs into N shards via hash bucketing.
3. Run N shard crawls in parallel.
4. Merge shard JSONL files.
5. Run final CSV + dedupe through `inventory_pipeline.py --skip-crawl`.

Important detail:

- Shards run with `--seed-only true`.
- This design makes shard scope deterministic and avoids shard overlap expansion from discovered links.

## Progress and Monitoring

- `ProgressExtension` writes periodic JSON snapshots (`crawl_progress.json` or per-shard files).
- `watch_progress.py` prints single-run status.
- `watch_parallel_progress.py` aggregates shard status from `parallel_manifest.json`.
- `monitor_full_crawl.sh` combines progress, file counts, log tail, and optional in-progress CSV check-ins.
