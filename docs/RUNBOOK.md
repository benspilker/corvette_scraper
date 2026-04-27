# Runbook

## 1) Setup

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

### Ubuntu / WSL

```bash
chmod +x scripts/setup_ubuntu.sh scripts/run_inventory_linux.sh scripts/monitor_full_crawl.sh
./scripts/setup_ubuntu.sh
```

## 2) Single Crawl (default)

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

## 3) Resume an Interrupted Single Crawl

Re-run with the same `--jobdir`:

```powershell
.\.venv\Scripts\python .\scripts\inventory_pipeline.py --jobdir .scrapy\jobs\full_inventory
```

If crawl is done and you only want to rebuild CSV outputs:

```powershell
.\.venv\Scripts\python .\scripts\inventory_pipeline.py --skip-crawl
```

## 4) Parallel Crawl

Start with 4 shards:

```powershell
.\.venv\Scripts\python .\scripts\parallel_pipeline.py --shards 4 --work-dir parallel_run
```

Tune shard count:

- `--shards 2` for lower resource use.
- `--shards 6` or `--shards 8` for higher throughput if machine/network can sustain it.

Parallel outputs:

- `parallel_run\outputs\parts_parallel_merged.jl`
- `parallel_run\outputs\parts_parallel_merged.csv`
- `parallel_run\outputs\parts_parallel_merged_dedup.csv`

## 5) Progress Monitoring

Single run:

```powershell
.\.venv\Scripts\python .\scripts\watch_progress.py --file crawl_progress.json --interval 5
```

Parallel run:

```powershell
.\.venv\Scripts\python .\scripts\watch_parallel_progress.py --manifest parallel_run\parallel_manifest.json --interval 10 --details
```

Unified Linux/WSL monitor:

```bash
scripts/monitor_full_crawl.sh
```

## 6) Linux / WSL Modes

Headed smoke test:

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

## 7) Operational Defaults

- Scraper obeys robots (`ROBOTSTXT_OBEY=True`).
- Crawl speed is conservative (`CONCURRENT_REQUESTS_PER_DOMAIN=1`).
- Browser is Playwright Chromium through `scrapy-playwright`.
