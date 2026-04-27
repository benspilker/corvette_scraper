# Troubleshooting

## Cloudflare block pages

Symptoms:

- Crawl exits early.
- Log includes block text similar to `Attention Required` or `Sorry, you have been blocked`.

Actions:

1. Run headed mode first and complete any interactive verification.
2. Resume with the same `--jobdir`.
3. Keep request rate conservative.

## Empty or tiny CSV output

Check:

1. `audit_summary.json` for `items_emitted`.
2. `crawl_progress.json` for `responses_received` and `items_scraped`.
3. Whether seed scope is too narrow (`--seed-file` + `--seed-only true`).

Common causes:

- Seed file has too few/invalid URLs.
- Crawl blocked before product pages were processed.
- Crawl stopped early due to interruption.

## `playwright` or browser launch errors

Symptoms:

- Errors mentioning missing Chromium/browser executable.

Fix:

```powershell
pip install -r requirements.txt
playwright install chromium
```

On Linux/WSL also run:

```bash
./scripts/setup_ubuntu.sh
```

## WSL headed mode shows no browser

Cause:

- `DISPLAY` is not configured (no WSLg/X server path).

Fix options:

1. Use WSLg/valid X display and run `--mode headed`.
2. Use xvfb mode instead:

```bash
./scripts/run_inventory_linux.sh --mode xvfb -- --jobdir .scrapy/jobs/full_inventory_linux
```

## Parallel run appears stalled

Check:

1. `scripts/watch_parallel_progress.py --manifest parallel_run/parallel_manifest.json --details`
2. Per-shard logs under `parallel_run/logs/`.
3. Per-shard progress JSON under `parallel_run/progress/`.

If needed:

- Re-run with same `--work-dir` to reuse shard `JOBDIR`s.

## JSON decode errors while rebuilding CSV

If `inventory_pipeline.py --skip-crawl` reports JSON decode skips:

- This can happen when JSONL is read while an active crawl is still writing.
- Re-run after crawl completes for clean final counts.

## Python 3.14 shutdown warnings

You may see asyncio shutdown warnings from `scrapy-playwright` on completion.

- If output files were written and crawl stats are final, this is usually non-fatal.
- You can continue using the generated CSV/JSONL outputs.
