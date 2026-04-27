import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse, urlunparse
from urllib.request import Request, urlopen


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


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def default_python_bin() -> str:
    if os.name == "nt":
        return ".\\.venv\\Scripts\\python"
    return "./.venv/bin/python"


def default_scrapy_bin() -> str:
    if os.name == "nt":
        return ".\\.venv\\Scripts\\scrapy"
    return "./.venv/bin/scrapy"


def normalize_seed_url(url: str) -> str:
    token = clean(url)
    if not token:
        return ""
    token, _fragment = urldefrag(token)
    parsed = urlparse(token)
    if parsed.scheme not in {"http", "https"}:
        return ""

    netloc = parsed.netloc.lower()
    if netloc == "corvettecentral.com":
        netloc = "www.corvettecentral.com"
    if not netloc.endswith("corvettecentral.com"):
        return ""

    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")

    return urlunparse(("https", netloc, path, "", "", ""))


def fetch_url_bytes(url: str, timeout_seconds: int) -> bytes:
    req = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/135.0.0.0 Safari/537.36"
            )
        },
    )
    with urlopen(req, timeout=timeout_seconds) as response:
        payload = response.read()
    if url.lower().endswith(".gz") or payload.startswith(b"\x1f\x8b"):
        payload = gzip.decompress(payload)
    return payload


def parse_sitemap_payload(payload: bytes) -> tuple[list[str], list[str]]:
    sitemap_urls: list[str] = []
    page_urls: list[str] = []

    root = ET.fromstring(payload)
    root_name = local_name(root.tag)

    if root_name == "sitemapindex":
        for sitemap in root:
            if local_name(sitemap.tag) != "sitemap":
                continue
            for child in sitemap:
                if local_name(child.tag) == "loc" and child.text:
                    sitemap_urls.append(clean(child.text))
    elif root_name == "urlset":
        for url_node in root:
            if local_name(url_node.tag) != "url":
                continue
            for child in url_node:
                if local_name(child.tag) == "loc" and child.text:
                    page_urls.append(clean(child.text))
    else:
        # Best-effort fallback for uncommon sitemap wrappers.
        for elem in root.iter():
            if local_name(elem.tag) == "loc" and elem.text:
                page_urls.append(clean(elem.text))

    return sitemap_urls, page_urls


def collect_sitemap_urls(
    sitemap_url: str,
    timeout_seconds: int,
    max_urls: int,
) -> list[str]:
    normalized_sitemap = normalize_seed_url(sitemap_url)
    if not normalized_sitemap:
        raise ValueError(f"Invalid sitemap URL: {sitemap_url}")

    queue: deque[str] = deque([normalized_sitemap])
    seen_sitemaps: set[str] = set()
    discovered_urls: set[str] = set()

    while queue:
        current = queue.popleft()
        if current in seen_sitemaps:
            continue
        seen_sitemaps.add(current)

        try:
            payload = fetch_url_bytes(current, timeout_seconds=timeout_seconds)
        except Exception as exc:  # pragma: no cover - network dependent
            print(f"[warn] failed to fetch sitemap {current}: {exc}")
            continue

        try:
            sitemap_urls, page_urls = parse_sitemap_payload(payload)
        except ET.ParseError as exc:
            print(f"[warn] failed to parse sitemap {current}: {exc}")
            continue

        for sitemap_loc in sitemap_urls:
            normalized = normalize_seed_url(sitemap_loc)
            if normalized and normalized not in seen_sitemaps:
                queue.append(normalized)

        for page_loc in page_urls:
            normalized = normalize_seed_url(page_loc)
            if not normalized:
                continue
            discovered_urls.add(normalized)
            if max_urls > 0 and len(discovered_urls) >= max_urls:
                return sorted(discovered_urls)

    return sorted(discovered_urls)


def collect_nav_seed_urls(homepage_url: str, timeout_seconds: int) -> list[str]:
    try:
        payload = fetch_url_bytes(homepage_url, timeout_seconds=timeout_seconds)
    except Exception as exc:  # pragma: no cover - network dependent
        print(f"[warn] failed to fetch homepage for nav seeds: {exc}")
        return []

    html = payload.decode("utf-8", errors="ignore")
    hrefs = re.findall(r'href=["\']([^"\']+)["\']', html, flags=re.IGNORECASE)

    candidates: set[str] = set()
    for href in hrefs:
        absolute = urljoin(homepage_url, href)
        normalized = normalize_seed_url(absolute)
        if not normalized:
            continue

        path = urlparse(normalized).path.lower()
        if re.search(r"/c[1-8]-", path):
            candidates.add(normalized)
            continue
        if re.search(r"/swap-meet/c[1-8]-", path):
            candidates.add(normalized)
            continue
        if "/accessory" in path or "/paragon" in path or "/apparel" in path:
            candidates.add(normalized)
            continue

    return sorted(candidates)


def partition_urls(urls: list[str], shard_count: int) -> list[list[str]]:
    shards: list[list[str]] = [[] for _ in range(shard_count)]
    for url in urls:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
        bucket = int(digest, 16) % shard_count
        shards[bucket].append(url)
    return shards


def write_seed_files(shards: list[list[str]], seeds_dir: Path) -> list[Path]:
    seeds_dir.mkdir(parents=True, exist_ok=True)
    seed_files: list[Path] = []
    for index, urls in enumerate(shards):
        path = seeds_dir / f"shard_{index:02d}_seeds.txt"
        path.write_text("\n".join(urls) + ("\n" if urls else ""), encoding="utf-8")
        seed_files.append(path)
    return seed_files


def load_seed_urls_file(path: Path) -> list[str]:
    if not path.exists():
        raise FileNotFoundError(f"Seed URL file not found: {path}")

    seen: set[str] = set()
    output: list[str] = []
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        normalized = normalize_seed_url(raw_line)
        if not normalized:
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        output.append(normalized)
    return output


def merge_jsonl_files(input_paths: list[Path], output_path: Path) -> tuple[int, int]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines_written = 0
    files_merged = 0

    with output_path.open("w", encoding="utf-8") as outfile:
        for path in input_paths:
            if not path.exists():
                continue
            files_merged += 1
            with path.open("r", encoding="utf-8", errors="ignore") as infile:
                for raw_line in infile:
                    line = raw_line.strip()
                    if not line:
                        continue
                    outfile.write(line + "\n")
                    lines_written += 1
    return files_merged, lines_written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Parallel crawl pipeline: build shard seeds -> run shard crawls -> merge -> final CSV + dedupe."
    )
    parser.add_argument("--python-bin", default=default_python_bin(), help="Python executable.")
    parser.add_argument("--scrapy-bin", default=default_scrapy_bin(), help="Scrapy executable.")
    parser.add_argument("--work-dir", default="parallel_run", help="Working directory for shards and outputs.")
    parser.add_argument("--shards", type=int, default=4, help="Number of parallel shard crawls.")
    parser.add_argument("--sitemap-url", default="https://www.corvettecentral.com/sitemap.xml", help="Root sitemap URL.")
    parser.add_argument("--homepage-url", default="https://www.corvettecentral.com/", help="Homepage URL for nav seeds.")
    parser.add_argument(
        "--seed-urls-file",
        default="",
        help="Optional newline-delimited seed URL file. When set, sitemap discovery is skipped.",
    )
    parser.add_argument(
        "--include-nav-seeds",
        type=parse_bool_flag,
        default="true",
        help="Include homepage nav seed URLs in shard universe: true/false.",
    )
    parser.add_argument("--max-seed-urls", type=int, default=0, help="Cap discovered seed URLs (0 = unlimited).")
    parser.add_argument("--timeout-seconds", type=int, default=45, help="Network timeout for sitemap/nav fetch.")
    parser.add_argument("--max-listing-pages", type=int, default=200000, help="Spider max listing pages.")
    parser.add_argument(
        "--extract-variant-skus",
        type=parse_bool_flag,
        default="true",
        help="Extract variant SKUs in shard runs: true/false.",
    )
    parser.add_argument("--progress-every-seconds", type=int, default=30, help="Shard progress write interval.")
    parser.add_argument("--prepare-only", action="store_true", help="Build seeds + manifest only (do not run crawls).")
    parser.add_argument("--skip-crawl", action="store_true", help="Skip shard crawl execution and reuse existing shard JSONL.")
    parser.add_argument("--skip-merge", action="store_true", help="Skip JSONL merge + final CSV build.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.shards < 1:
        raise ValueError("--shards must be >= 1")

    work_dir = Path(args.work_dir)
    shards_dir = work_dir / "shards"
    outputs_dir = work_dir / "outputs"
    logs_dir = work_dir / "logs"
    jobs_dir = work_dir / "jobs"
    progress_dir = work_dir / "progress"
    audits_dir = work_dir / "audits"
    manifest_path = work_dir / "parallel_manifest.json"

    for directory in (shards_dir, outputs_dir, logs_dir, jobs_dir, progress_dir, audits_dir):
        directory.mkdir(parents=True, exist_ok=True)

    seed_urls_file = Path(args.seed_urls_file) if clean(args.seed_urls_file) else None
    if seed_urls_file:
        sitemap_urls = load_seed_urls_file(seed_urls_file)
    else:
        sitemap_urls = collect_sitemap_urls(
            sitemap_url=args.sitemap_url,
            timeout_seconds=max(5, int(args.timeout_seconds)),
            max_urls=max(0, int(args.max_seed_urls)),
        )
    if not sitemap_urls:
        source = str(seed_urls_file) if seed_urls_file else args.sitemap_url
        raise RuntimeError(f"No URLs discovered from seed source: {source}")

    nav_urls: list[str] = []
    if args.include_nav_seeds == "true":
        nav_urls = collect_nav_seed_urls(
            homepage_url=args.homepage_url,
            timeout_seconds=max(5, int(args.timeout_seconds)),
        )

    all_seed_urls = sorted(set(sitemap_urls + nav_urls))
    shards = partition_urls(all_seed_urls, shard_count=args.shards)
    seed_files = write_seed_files(shards, seeds_dir=shards_dir)

    shard_records: list[dict[str, Any]] = []
    for index, seed_file in enumerate(seed_files):
        shard_records.append(
            {
                "index": index,
                "seed_file": seed_file.as_posix(),
                "seed_url_count": len(shards[index]),
                "jsonl_path": (outputs_dir / f"shard_{index:02d}.jl").as_posix(),
                "log_path": (logs_dir / f"shard_{index:02d}.log").as_posix(),
                "jobdir": (jobs_dir / f"shard_{index:02d}").as_posix(),
                "progress_file": (progress_dir / f"shard_{index:02d}_progress.json").as_posix(),
                "audit_missing_file": (audits_dir / f"shard_{index:02d}_missing.csv").as_posix(),
                "audit_summary_file": (audits_dir / f"shard_{index:02d}_summary.json").as_posix(),
            }
        )

    merged_jsonl_path = outputs_dir / "parts_parallel_merged.jl"
    merged_csv_path = outputs_dir / "parts_parallel_merged.csv"
    merged_dedup_csv_path = outputs_dir / "parts_parallel_merged_dedup.csv"

    manifest = {
        "created_from_sitemap_url": args.sitemap_url if not seed_urls_file else "",
        "created_from_seed_urls_file": seed_urls_file.as_posix() if seed_urls_file else "",
        "created_from_homepage_url": args.homepage_url,
        "include_nav_seeds": args.include_nav_seeds == "true",
        "seed_url_total": len(all_seed_urls),
        "shard_count": args.shards,
        "shards": shard_records,
        "merged_jsonl_path": merged_jsonl_path.as_posix(),
        "merged_csv_path": merged_csv_path.as_posix(),
        "merged_dedup_csv_path": merged_dedup_csv_path.as_posix(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"Manifest path: {manifest_path}")
    print(f"Total seed URLs: {len(all_seed_urls)}")
    print(f"Shard count: {args.shards}")
    for shard in shard_records:
        print(f"  shard {shard['index']:02d}: seed_urls={shard['seed_url_count']}")

    if args.prepare_only:
        print("Prepare-only mode enabled; skipping crawl and merge.")
        return

    if not args.skip_crawl:
        running: list[tuple[int, subprocess.Popen[Any], Any]] = []
        for shard in shard_records:
            command = [
                args.python_bin,
                "scripts/inventory_pipeline.py",
                "--scrapy-bin",
                args.scrapy_bin,
                "--jsonl-path",
                shard["jsonl_path"],
                "--jobdir",
                shard["jobdir"],
                "--audit-missing-file",
                shard["audit_missing_file"],
                "--audit-summary-file",
                shard["audit_summary_file"],
                "--max-listing-pages",
                str(args.max_listing_pages),
                "--sitemap-schedule-all",
                "false",
                "--extract-variant-skus",
                args.extract_variant_skus,
                "--progress-file",
                shard["progress_file"],
                "--progress-every-seconds",
                str(max(5, int(args.progress_every_seconds))),
                "--seed-file",
                shard["seed_file"],
                "--seed-only",
                "true",
                "--skip-csv",
                "--skip-dedup",
            ]

            log_handle = open(shard["log_path"], "w", encoding="utf-8")
            process = subprocess.Popen(command, stdout=log_handle, stderr=subprocess.STDOUT)
            running.append((shard["index"], process, log_handle))
            print(f"Started shard {shard['index']:02d} pid={process.pid}")

        failures: list[int] = []
        for shard_index, process, log_handle in running:
            exit_code = process.wait()
            log_handle.close()
            print(f"Shard {shard_index:02d} exited with code {exit_code}")
            if exit_code != 0:
                failures.append(shard_index)

        if failures:
            raise RuntimeError(f"Shard crawl failures detected: {failures}")

    if args.skip_merge:
        print("Skip-merge mode enabled; shard outputs left unmerged.")
        return

    jsonl_inputs = [Path(shard["jsonl_path"]) for shard in shard_records]
    merged_files, merged_lines = merge_jsonl_files(jsonl_inputs, merged_jsonl_path)
    print(f"Merged JSONL files: {merged_files}")
    print(f"Merged JSONL lines: {merged_lines}")
    print(f"Merged JSONL path: {merged_jsonl_path}")

    csv_cmd = [
        args.python_bin,
        "scripts/inventory_pipeline.py",
        "--skip-crawl",
        "--jsonl-path",
        merged_jsonl_path.as_posix(),
        "--csv-path",
        merged_csv_path.as_posix(),
        "--dedup-csv-path",
        merged_dedup_csv_path.as_posix(),
    ]
    subprocess.run(csv_cmd, check=True)
    print(f"Merged CSV path: {merged_csv_path}")
    print(f"Merged dedup CSV path: {merged_dedup_csv_path}")


if __name__ == "__main__":
    main()
