from __future__ import annotations

import csv
import gc
import json
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Callable, Optional

import yaml

from storage.cache import CdxRecord, RawCache, RawPageRecord, utc_now_iso

from .fetcher import HttpFetcher

CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
WAYBACK_RAW_URL = "https://web.archive.org/web/{timestamp}id_/{original_url}"

JOB_BOARD_PROBE_PATTERNS = [
    ("careerviet.vn", "careerviet.vn/vi/tim-viec-lam/*"),
    ("topcv.vn", "topcv.vn/viec-lam/*"),
    ("ub.com.vn", "ub.com.vn/viec-lam/*"),
    ("vietjobs.vn", "vietjobs.vn/*"),
    ("vietnamworks.com", "vietnamworks.com/*-jv"),
    ("itviec.com", "itviec.com/it-jobs/*"),
]


def _emit(
    msg: str,
    level: str = "info",
    on_log: Optional[Callable[[str, str], None]] = None,
) -> None:
    if on_log is not None:
        on_log(msg, level)
    else:
        print(msg, flush=True)


def _should_stop(
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> bool:
    if pause_check is not None:
        pause_check()
    return bool(stop_check and stop_check())


def _load_bank_career_patterns(banks_config: Path | str) -> list[tuple[str, str, str]]:
    with open(banks_config, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    patterns: list[tuple[str, str, str]] = []
    for bank in data.get("banks", []):
        bid = bank["id"]
        for dom in bank.get("career_domains", []):
            patterns.append((bid, dom, f"{dom}/*"))
    return patterns


def _query_cdx(
    fetcher: HttpFetcher,
    url_pattern: str,
    from_year: int,
    to_year: int,
    limit: int = 1000,
    collapse: str = "digest",
    filter_regex: Optional[str] = None,
) -> tuple[list[dict[str, str]], Optional[str], int, float]:
    params: list[tuple[str, str]] = [
        ("url", url_pattern),
        ("from", f"{from_year}0101"),
        ("to", f"{to_year}1231"),
        ("output", "json"),
        ("fl", "timestamp,original,mimetype,statuscode,digest"),
        ("filter", "statuscode:200"),
        ("filter", "mimetype:text/html"),
        ("collapse", collapse),
        ("limit", str(limit)),
    ]
    if filter_regex:
        params.append(("filter", f"original:{filter_regex}"))

    from urllib.parse import urlencode

    full_url = f"{CDX_ENDPOINT}?{urlencode(params)}"
    res = fetcher.get(full_url)
    if res.error or not res.text:
        return [], res.error or "empty_response", res.bytes_received, res.elapsed_sec

    try:
        rows = json.loads(res.text)
    except json.JSONDecodeError:
        return [], "invalid_json", res.bytes_received, res.elapsed_sec

    if not rows or len(rows) < 2:
        return [], None, res.bytes_received, res.elapsed_sec

    header = rows[0]
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        if len(row) == len(header):
            out.append(dict(zip(header, row)))
    return out, None, res.bytes_received, res.elapsed_sec


class _SpeedTracker:
    def __init__(self) -> None:
        self.samples: deque[tuple[int, float]] = deque(maxlen=8)
        self.start_ts = time.monotonic()

    def record(self, nbytes: int, elapsed: float) -> None:
        if elapsed > 0:
            self.samples.append((nbytes, elapsed))

    def net_kbps(self) -> float:
        tot_b = sum(b for b, _ in self.samples)
        tot_t = sum(t for _, t in self.samples)
        if tot_t <= 0:
            return 0.0
        return round((tot_b / 1024.0) / tot_t, 1)

    def pages_per_min(self, count: int) -> float:
        elapsed = max(1.0, time.monotonic() - self.start_ts)
        return round((count / elapsed) * 60.0, 1)


def probe_wayback_coverage(
    banks_config: Path | str,
    output_csv: Path | str,
    from_year: int = 2019,
    to_year: int = 2026,
    limit_per_query: int = 500,
    min_delay: float = 0.6,
    max_delay: float = 1.2,
    timeout: float = 20.0,
    max_retries: int = 2,
    max_consecutive_429: int = 3,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> list[dict[str, object]]:
    """
    Lightweight Wayback CDX feasibility probe across job boards and bank career domains.
    Checks hit counts by year without downloading full HTML bodies.
    """
    bank_patterns = _load_bank_career_patterns(banks_config)
    targets: list[tuple[str, str, str]] = [
        ("BOARD", label, pat) for label, pat in JOB_BOARD_PROBE_PATTERNS
    ] + bank_patterns

    results: list[dict[str, object]] = []
    years = list(range(from_year, to_year + 1))
    total = len(targets)
    consecutive_429 = 0
    errors_count = 0
    speed = _SpeedTracker()

    with HttpFetcher(
        min_delay=min_delay,
        max_delay=max_delay,
        timeout=timeout,
        max_retries=max_retries,
    ) as fetcher:
        for idx, (group_type, label, pattern) in enumerate(targets, start=1):
            if _should_stop(stop_check, pause_check):
                break

            rows, err, nbytes, req_sec = _query_cdx(
                fetcher=fetcher,
                url_pattern=pattern,
                from_year=from_year,
                to_year=to_year,
                limit=limit_per_query,
                collapse="urlkey",
            )
            speed.record(nbytes, req_sec)
            status_msg = f"error={err}" if err else f"{len(rows)} hits"
            _emit(
                f"[{idx}/{total}] {group_type} {label} ({pattern}) -> {status_msg}",
                "warning" if err else "info",
                on_log,
            )

            if err:
                errors_count += 1
            if err and "429" in err:
                consecutive_429 += 1
            else:
                consecutive_429 = 0

            year_counts: dict[int, int] = defaultdict(int)
            for r in rows:
                ts = r.get("timestamp", "")
                if len(ts) >= 4 and ts[:4].isdigit():
                    year_counts[int(ts[:4])] += 1

            entry: dict[str, object] = {
                "group": group_type,
                "target": label,
                "url_pattern": pattern,
                "sample_total": len(rows),
                "hit_limit": len(rows) >= limit_per_query,
                "error": err or "",
            }
            for y in years:
                entry[str(y)] = year_counts.get(y, 0)
            results.append(entry)

            if on_progress is not None:
                on_progress(
                    {
                        "completed_tasks": idx,
                        "total_tasks": total,
                        "fetched_ok": len(results) - errors_count,
                        "skipped_cached": 0,
                        "failed": errors_count,
                        "net_kbps": speed.net_kbps(),
                        "pages_per_min": speed.pages_per_min(idx),
                        "current_action": f"Wayback Probe: {label}",
                        "last_error": err or "",
                    }
                )

            if low_resource_mode and idx % 5 == 0:
                gc.collect()

            if max_consecutive_429 > 0 and consecutive_429 >= max_consecutive_429:
                _emit(
                    f"[WARN] Wayback Machine CDX returned HTTP 429 {max_consecutive_429} times in a row "
                    "(IP rate-limited); stopping remaining Wayback queries.",
                    "warning",
                    on_log,
                )
                break

    out_path = Path(output_csv)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["group", "target", "url_pattern", "sample_total", "hit_limit", "error"] + [
        str(y) for y in years
    ]
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    return results


def _bank_url_slug_regex(banks_config: Path | str) -> str:
    with open(banks_config, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    tokens: list[str] = []
    for bank in data.get("banks", []):
        name_en = bank["name_en"].lower().replace(" ", "")
        if len(name_en) >= 4:
            tokens.append(name_en)
        for alias in bank.get("aliases", []):
            ascii_slug = (
                alias.lower()
                .replace(" ", "-")
                .replace("ngân-hàng-", "")
                .replace("tmcp-", "")
            )
            if ascii_slug.isascii() and len(ascii_slug) >= 4:
                tokens.append(ascii_slug)
        tokens.append("ngan-hang")
    unique_tokens = sorted(set(tokens))
    return "(?i).*(" + "|".join(unique_tokens) + ").*"


def discover_wayback_cdx(
    db_path: Path | str,
    banks_config: Path | str,
    from_year: int = 2019,
    to_year: int = 2026,
    limit_per_domain: int = 2000,
    include_boards: bool = True,
    include_bank_portals: bool = True,
    min_delay: float = 1.0,
    max_delay: float = 1.8,
    timeout: float = 45.0,
    max_retries: int = 3,
    max_consecutive_429: int = 3,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> dict[str, int]:
    """Queries Wayback CDX for bank career pages & bank-related job board URLs and caches them."""
    queries: list[tuple[str, str, Optional[str]]] = []

    if include_bank_portals:
        for _bank_id, dom, pat in _load_bank_career_patterns(banks_config):
            queries.append((dom, pat, None))

    if include_boards:
        bank_regex = _bank_url_slug_regex(banks_config)
        for dom, pat in JOB_BOARD_PROBE_PATTERNS:
            queries.append((dom, pat, bank_regex))

    discovered_total = 0
    inserted_total = 0
    consecutive_429 = 0
    errors_count = 0
    total = len(queries)
    speed = _SpeedTracker()

    with (
        RawCache(db_path) as cache,
        HttpFetcher(
            min_delay=min_delay,
            max_delay=max_delay,
            timeout=timeout,
            max_retries=max_retries,
        ) as fetcher,
    ):
        for idx, (dom, pat, regex_filter) in enumerate(queries, start=1):
            if _should_stop(stop_check, pause_check):
                break

            rows, err, nbytes, req_sec = _query_cdx(
                fetcher=fetcher,
                url_pattern=pat,
                from_year=from_year,
                to_year=to_year,
                limit=limit_per_domain,
                collapse="digest",
                filter_regex=regex_filter,
            )
            speed.record(nbytes, req_sec)
            _emit(
                f"[CDX {idx}/{total}] {pat} -> {err if err else len(rows)}",
                "warning" if err else "info",
                on_log,
            )
            if err:
                errors_count += 1
            if err and "429" in err:
                consecutive_429 += 1
                if max_consecutive_429 > 0 and consecutive_429 >= max_consecutive_429:
                    _emit(
                        f"[WARN] Wayback Machine CDX returned HTTP 429 {max_consecutive_429} times in a row "
                        "(IP rate-limited); stopping remaining Wayback queries.",
                        "warning",
                        on_log,
                    )
                    break
            else:
                consecutive_429 = 0

            discovered_total += len(rows)
            cdx_records = [
                CdxRecord(
                    original_url=r["original"],
                    timestamp=r["timestamp"],
                    digest=r.get("digest", ""),
                    mimetype=r.get("mimetype", ""),
                    statuscode=r.get("statuscode", ""),
                    domain=dom,
                    query_tag=pat,
                )
                for r in rows
                if r.get("original") and r.get("timestamp")
            ]
            inserted_total += cache.add_cdx_records(cdx_records)

            if on_progress is not None:
                on_progress(
                    {
                        "completed_tasks": idx,
                        "total_tasks": total,
                        "fetched_ok": inserted_total,
                        "skipped_cached": max(0, discovered_total - inserted_total),
                        "failed": errors_count,
                        "net_kbps": speed.net_kbps(),
                        "pages_per_min": speed.pages_per_min(idx),
                        "current_action": f"CDX: {dom}",
                        "last_error": err or "",
                    }
                )
            if low_resource_mode and idx % 5 == 0:
                gc.collect()

    return {"discovered": discovered_total, "inserted_new": inserted_total}


def fetch_pending_wayback(
    db_path: Path | str,
    max_pages: int = 200,
    domain: Optional[str] = None,
    min_delay: float = 1.2,
    max_delay: float = 2.2,
    timeout: float = 35.0,
    max_retries: int = 3,
    max_consecutive_429: int = 3,
    low_resource_mode: bool = False,
    job_paths_only: bool = False,
    distinct_urls: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> dict[str, int]:
    """Downloads raw HTML snapshots for pending CDX records into raw_cache.sqlite.

    With `job_paths_only`/`distinct_urls` the queue is restricted to one capture per
    distinct job-detail URL. Measured on this cache: 27,367 pending captures collapse
    to 4,887 such URLs, because career homepages are archived hundreds of times each.
    """
    stats = {"fetched_ok": 0, "skipped_dup_digest": 0, "failed": 0}
    consecutive_429 = 0
    speed = _SpeedTracker()

    with (
        RawCache(db_path) as cache,
        HttpFetcher(
            min_delay=min_delay,
            max_delay=max_delay,
            timeout=timeout,
            max_retries=max_retries,
        ) as fetcher,
    ):
        pending = list(
            cache.iter_pending_cdx(
                limit=max_pages,
                domain=domain,
                job_paths_only=job_paths_only,
                distinct_urls=distinct_urls,
            )
        )
        total = len(pending)
        for idx, row in enumerate(pending, start=1):
            if _should_stop(stop_check, pause_check):
                break

            cdx_key = row["cdx_key"]
            orig_url = row["original_url"]
            ts = row["timestamp"]
            digest = row["digest"]
            fetch_key = f"wayback:{ts}:{orig_url}"
            last_err = ""

            if cache.has_fetch_key(fetch_key) or cache.has_digest(digest):
                cache.mark_cdx_fetched(cdx_key)
                stats["skipped_dup_digest"] += 1
            else:
                wb_url = WAYBACK_RAW_URL.format(timestamp=ts, original_url=orig_url)
                res = fetcher.get(wb_url)
                speed.record(res.bytes_received, res.elapsed_sec)
                cache.save_page(
                    RawPageRecord(
                        fetch_key=fetch_key,
                        original_url=orig_url,
                        source=f"wayback:{row['domain']}",
                        bank_hint=None,
                        query_tag=row["query_tag"],
                        wayback_timestamp=ts,
                        wayback_digest=digest,
                        status_code=res.status_code,
                        raw_html=res.text,
                        fetched_at=utc_now_iso(),
                        error=res.error,
                    )
                )
                cache.mark_cdx_fetched(cdx_key)
                if res.error:
                    stats["failed"] += 1
                    last_err = res.error
                    if "429" in res.error:
                        consecutive_429 += 1
                        if max_consecutive_429 > 0 and consecutive_429 >= max_consecutive_429:
                            _emit(
                                f"[WARN] Wayback snapshot downloads hit HTTP 429 {max_consecutive_429} times in a row; stopping.",
                                "warning",
                                on_log,
                            )
                            break
                    else:
                        consecutive_429 = 0
                else:
                    consecutive_429 = 0
                    stats["fetched_ok"] += 1

            if on_progress is not None:
                on_progress(
                    {
                        "completed_tasks": idx,
                        "total_tasks": total,
                        "fetched_ok": stats["fetched_ok"],
                        "skipped_cached": stats["skipped_dup_digest"],
                        "failed": stats["failed"],
                        "net_kbps": speed.net_kbps(),
                        "pages_per_min": speed.pages_per_min(idx),
                        "current_action": f"Wayback: {row['domain']} ({idx}/{total})",
                        "last_error": last_err,
                    }
                )
            if low_resource_mode and idx % 10 == 0:
                gc.collect()

    return stats
