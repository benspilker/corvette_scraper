# Corvette Central Scraper (GitHub Package)

Clean Playwright-only package for crawling Corvette Central inventory.

## What this package includes

- Single crawler pipeline (resumable): `scripts/inventory_pipeline.py`
- Parallel shard pipeline: `scripts/parallel_pipeline.py`
- Live progress monitors:
  - `scripts/watch_progress.py`
  - `scripts/watch_parallel_progress.py`
- Linux/WSL runners:
  - `scripts/setup_ubuntu.sh`
  - `scripts/run_inventory_linux.sh`
  - `scripts/monitor_full_crawl.sh`

Exported fields:

- `part_number`
- `variant_of`
- `category_path`
- `model_bucket`
- `name`
- `description`
- `price`
- `msrp`
- `url`

## Install (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

## Install (Ubuntu / WSL)

```bash
chmod +x scripts/setup_ubuntu.sh scripts/run_inventory_linux.sh scripts/monitor_full_crawl.sh
./scripts/setup_ubuntu.sh
```

## Run: Single (resumable)

```powershell
.\.venv\Scripts\python .\scripts\inventory_pipeline.py
```

Default outputs:

- `parts_full.jl`
- `parts_full.csv`
- `parts_full_dedup.csv`
- `audit_missing_part_urls.csv`
- `audit_summary.json`
- `crawl_progress.json`

Resume by re-running the same command with the same `--jobdir`.

## Run: Parallel

```powershell
.\.venv\Scripts\python .\scripts\parallel_pipeline.py --shards 4 --work-dir parallel_run
```

Notes:

- `--shards` is configurable. `4` is only a starting point.
- Parallel output files are written under `parallel_run/outputs/`.

## Progress Monitoring

Single crawl:

```powershell
.\.venv\Scripts\python .\scripts\watch_progress.py --file crawl_progress.json --interval 5
```

Parallel crawl:

```powershell
.\.venv\Scripts\python .\scripts\watch_parallel_progress.py --manifest parallel_run\parallel_manifest.json --interval 10 --details
```

## Linux / WSL xvfb examples

Headed test:

```bash
./scripts/run_inventory_linux.sh --mode headed -- --max-listing-pages 5000
```

Foreground xvfb:

```bash
./scripts/run_inventory_linux.sh --mode xvfb -- --jobdir .scrapy/jobs/full_inventory_linux
```

Detached xvfb:

```bash
./scripts/run_inventory_linux.sh --mode xvfb-detached --log-file logs/inventory_linux.log -- --jobdir .scrapy/jobs/full_inventory_linux
```

## Documentation

- `docs/ARCHITECTURE.md`
- `docs/RUNBOOK.md`
- `docs/OUTPUT_SCHEMA.md`
- `docs/TROUBLESHOOTING.md`

## Publishing notes

- This folder is intentionally trimmed for GitHub.
- No previous crawl artifacts are included.
- Keep `ROBOTSTXT_OBEY=True` and respect target site limits.
- `example-run/example_inventory_sample.csv` is included as a small format reference sample.
