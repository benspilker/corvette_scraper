import argparse
import csv
import json
import os
import re
import subprocess
from collections import OrderedDict
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag

EXPORT_FIELDS = [
    "part_number",
    "variant_of",
    "category_path",
    "model_bucket",
    "name",
    "description",
    "price",
    "msrp",
    "url",
]


def default_scrapy_bin() -> str:
    if os.name == "nt":
        return ".\\.venv\\Scripts\\scrapy"
    return "./.venv/bin/scrapy"


def clean(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_bool_flag(value: str) -> str:
    lowered = clean(value).lower()
    if lowered in {"1", "true", "yes", "y"}:
        return "true"
    if lowered in {"0", "false", "no", "n"}:
        return "false"
    raise ValueError(f"Invalid boolean flag value: {value!r}")


def normalize_part_number(value: str) -> str:
    token = clean(value)
    token = re.sub(r"(?i)^part\s*#\s*", "", token)
    return token.upper()


def normalize_url(value: str) -> str:
    token = clean(value)
    if not token:
        return ""
    url, _fragment = urldefrag(token)
    return url.rstrip("/")


def better_value(field: str, current: str, candidate: str) -> str:
    cur = clean(current)
    cand = clean(candidate)
    if not cur:
        return cand
    if not cand:
        return cur

    if field in {"name", "description", "category_path"}:
        return cand if len(cand) > len(cur) else cur
    if field == "model_bucket":
        return cur if len(cur) >= len(cand) else cand
    return cur


def run_crawl(
    scrapy_bin: str,
    jsonl_path: Path,
    jobdir: Path,
    audit_missing_file: Path,
    audit_summary_file: Path,
    sitemap_schedule_all: str,
    max_listing_pages: int,
    extract_variant_skus: str,
    progress_enabled: str,
    progress_file: Path,
    progress_every_seconds: int,
    seed_file: Path | None,
    seed_only: str,
) -> None:
    # Step 1: Execute a resumable Playwright crawl into JSONL.
    cmd = [
        scrapy_bin,
        "crawl",
        "corvette_parts",
        "-o",
        str(jsonl_path),
        "-a",
        f"sitemap_schedule_all={sitemap_schedule_all}",
        "-a",
        f"max_listing_pages={max_listing_pages}",
        "-a",
        f"extract_variant_skus={extract_variant_skus}",
        "-a",
        f"audit_missing_file={audit_missing_file.as_posix()}",
        "-a",
        f"audit_summary_file={audit_summary_file.as_posix()}",
        "-a",
        f"seed_only={seed_only}",
        "-s",
        f"PROGRESS_ENABLED={progress_enabled}",
        "-s",
        f"PROGRESS_FILE={progress_file.as_posix()}",
        "-s",
        f"PROGRESS_EVERY_SECONDS={progress_every_seconds}",
        "-s",
        "LOG_LEVEL=INFO",
        "-s",
        f"JOBDIR={jobdir.as_posix()}",
    ]
    if seed_file:
        cmd.extend(["-a", f"seed_file={seed_file.as_posix()}"])
    subprocess.run(cmd, check=True)


def jsonl_to_csv(jsonl_path: Path, csv_path: Path) -> tuple[int, int, int]:
    # Step 2: Build a primary CSV from JSONL, deduping by part number.
    seen_part_numbers: set[str] = set()
    rows: list[dict[str, str]] = []
    input_lines = 0
    json_errors = 0

    with jsonl_path.open("r", encoding="utf-8") as infile:
        for raw_line in infile:
            line = raw_line.strip()
            if not line:
                continue
            input_lines += 1
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                # Live crawls can leave a trailing partial line while the file is being written.
                json_errors += 1
                continue
            part_number = clean(payload.get("part_number", ""))
            if not part_number:
                continue
            if part_number in seen_part_numbers:
                continue
            seen_part_numbers.add(part_number)
            rows.append({field: clean(payload.get(field, "")) for field in EXPORT_FIELDS})

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=EXPORT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    return input_lines, len(rows), json_errors


def dedupe_csv(input_path: Path, output_path: Path) -> tuple[int, int]:
    # Step 3: Optional second-pass dedupe with richer field merging.
    with input_path.open("r", encoding="utf-8", newline="") as infile:
        reader = csv.DictReader(infile)
        if not reader.fieldnames:
            raise ValueError("Input CSV has no header row.")
        fieldnames = reader.fieldnames

        grouped: OrderedDict[str, dict[str, str]] = OrderedDict()
        input_rows = 0
        for row in reader:
            input_rows += 1
            cleaned_row = {k: clean(v) for k, v in row.items()}

            normalized_part = normalize_part_number(cleaned_row.get("part_number", ""))
            normalized_link = normalize_url(cleaned_row.get("url", ""))
            if normalized_part:
                key = f"part:{normalized_part}"
            elif normalized_link:
                key = f"url:{normalized_link}"
            else:
                key = f"row:{input_rows}"

            if key not in grouped:
                grouped[key] = {field: cleaned_row.get(field, "") for field in fieldnames}
                continue

            merged = grouped[key]
            for field in fieldnames:
                merged[field] = better_value(field, merged.get(field, ""), cleaned_row.get(field, ""))
            grouped[key] = merged

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=fieldnames)
        writer.writeheader()
        for row in grouped.values():
            writer.writerow(row)

    return input_rows, len(grouped)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Playwright inventory pipeline: crawl -> CSV export -> optional second-pass dedupe."
    )
    parser.add_argument("--scrapy-bin", default=default_scrapy_bin(), help="Path to scrapy executable.")
    parser.add_argument("--jsonl-path", default="parts_full.jl", help="Primary JSONL crawl output path.")
    parser.add_argument("--csv-path", default="parts_full.csv", help="Primary CSV output path.")
    parser.add_argument("--dedup-csv-path", default="parts_full_dedup.csv", help="Second-pass deduped CSV path.")
    parser.add_argument("--jobdir", default=".scrapy\\jobs\\full_inventory", help="Scrapy JOBDIR for resume.")
    parser.add_argument(
        "--audit-missing-file",
        default="audit_missing_part_urls.csv",
        help="CSV audit output for probable product pages without part numbers.",
    )
    parser.add_argument(
        "--audit-summary-file",
        default="audit_summary.json",
        help="JSON crawl summary output written by the spider.",
    )
    parser.add_argument("--max-listing-pages", type=int, default=200000, help="Maximum listing pages to traverse.")
    parser.add_argument(
        "--sitemap-schedule-all",
        type=parse_bool_flag,
        default="true",
        help="Schedule all sitemap URLs as product candidates: true/false.",
    )
    parser.add_argument(
        "--extract-variant-skus",
        type=parse_bool_flag,
        default="true",
        help="Extract configurable variant SKUs: true/false.",
    )
    parser.add_argument(
        "--progress-enabled",
        type=parse_bool_flag,
        default="true",
        help="Write periodic crawl progress snapshots: true/false.",
    )
    parser.add_argument(
        "--progress-file",
        default="crawl_progress.json",
        help="Progress snapshot output path.",
    )
    parser.add_argument(
        "--progress-every-seconds",
        type=int,
        default=30,
        help="Progress snapshot write interval in seconds.",
    )
    parser.add_argument(
        "--seed-file",
        default="",
        help="Optional path to newline-delimited seed URLs for controlled crawl scope.",
    )
    parser.add_argument(
        "--seed-only",
        type=parse_bool_flag,
        default="false",
        help="Do not discover/schedule new URLs beyond provided seeds: true/false.",
    )
    parser.add_argument("--skip-crawl", action="store_true", help="Skip crawl and use existing JSONL file.")
    parser.add_argument("--skip-csv", action="store_true", help="Skip JSONL -> CSV conversion.")
    parser.add_argument("--skip-dedup", action="store_true", help="Skip second-pass CSV dedupe.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    jsonl_path = Path(args.jsonl_path)
    csv_path = Path(args.csv_path)
    dedup_csv_path = Path(args.dedup_csv_path)
    jobdir = Path(args.jobdir)
    audit_missing_file = Path(args.audit_missing_file)
    audit_summary_file = Path(args.audit_summary_file)
    progress_file = Path(args.progress_file)
    progress_every_seconds = max(5, int(args.progress_every_seconds))
    seed_file = Path(args.seed_file) if clean(args.seed_file) else None

    if not args.skip_crawl:
        run_crawl(
            scrapy_bin=args.scrapy_bin,
            jsonl_path=jsonl_path,
            jobdir=jobdir,
            audit_missing_file=audit_missing_file,
            audit_summary_file=audit_summary_file,
            sitemap_schedule_all=args.sitemap_schedule_all,
            max_listing_pages=args.max_listing_pages,
            extract_variant_skus=args.extract_variant_skus,
            progress_enabled=args.progress_enabled,
            progress_file=progress_file,
            progress_every_seconds=progress_every_seconds,
            seed_file=seed_file,
            seed_only=args.seed_only,
        )

    if not args.skip_csv:
        input_lines, output_rows, json_errors = jsonl_to_csv(jsonl_path=jsonl_path, csv_path=csv_path)
        print(f"JSONL lines scanned: {input_lines}")
        print(f"Primary CSV rows written: {output_rows}")
        if json_errors:
            print(f"JSON decode errors skipped: {json_errors}")
        print(f"Primary CSV path: {csv_path}")

    if not args.skip_dedup:
        input_rows, output_rows = dedupe_csv(input_path=csv_path, output_path=dedup_csv_path)
        print(f"Second-pass dedupe input rows: {input_rows}")
        print(f"Second-pass dedupe output rows: {output_rows}")
        print(f"Second-pass dedupe removed: {input_rows - output_rows}")
        print(f"Second-pass dedupe path: {dedup_csv_path}")


if __name__ == "__main__":
    main()
