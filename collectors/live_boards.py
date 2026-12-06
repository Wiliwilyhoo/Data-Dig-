from __future__ import annotations

import gc
import json
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import yaml
from bs4 import BeautifulSoup

from storage.cache import RawCache, RawPageRecord, utc_now_iso

from .fetcher import BrowserFetcher, HttpFetcher
from .parallel import DEFAULT_MAX_WORKERS, fetch_many
from .resilient import HostPacer, KNOWN_HARD_HOSTS, fetch_resilient

UBANK_IT_OPS_GROUPS = [
    "cntt-it",
    "data-ai",
    "devops-ha-tang",
    "an-ninh-thong-tin",
    "the-digital-banking",
    "van-hanh-operations",
    "thanh-toan-quoc-te",
]

UBANK_DETAIL_RE = re.compile(r"^https?://(?:www\.)?ub\.com\.vn/viec-lam/[a-z0-9-]+-\d+$", re.I)
TOPCV_DETAIL_RE = re.compile(r"^https?://(?:www\.)?topcv\.vn/viec-lam/[^/]+/\d+\.html$", re.I)
CAREERVIET_DETAIL_RE = re.compile(
    r"^https?://(?:www\.)?careerviet\.vn/vi/tim-viec-lam/.*\.[0-9A-Za-z]+\.html$",
    re.I,
)
ITVIEC_DETAIL_RE = re.compile(r"^https?://(?:www\.)?itviec\.com/it-jobs/[^/?#]+-\d+$", re.I)

PORTAL_LINK_PATTERNS: dict[str, re.Pattern[str]] = {
    "sap_rmk": re.compile(r"/job/.+/\d+/?$", re.I),
    "acb": re.compile(r"/job/[^/?#]+-\d+$", re.I),
    "shb": re.compile(r"/viec-lam/.*\.[0-9a-f]+\.html$", re.I),
    "ssb": re.compile(r"/jobs/[^/?#]+\.\d+$", re.I),
}

VNW_SEARCH_ENDPOINT = "https://ms.vietnamworks.com/job-search/v1.0/search"
VNW_HEADERS = {
    "Origin": "https://www.vietnamworks.com",
    "Referer": "https://www.vietnamworks.com/",
}


@dataclass(frozen=True)
class BoardAdapter:
    name: str
    job_link_regex: re.Pattern[str]
    strip_query: bool = False


BOARD_ADAPTERS: dict[str, BoardAdapter] = {
    "ubank": BoardAdapter(name="ubank", job_link_regex=UBANK_DETAIL_RE, strip_query=True),
    "topcv": BoardAdapter(name="topcv", job_link_regex=TOPCV_DETAIL_RE, strip_query=True),
    "careerviet": BoardAdapter(
        name="careerviet", job_link_regex=CAREERVIET_DETAIL_RE, strip_query=True
    ),
    "itviec": BoardAdapter(name="itviec", job_link_regex=ITVIEC_DETAIL_RE, strip_query=True),
}


class _SpeedTracker:
    def __init__(self) -> None:
        self.samples: deque[tuple[int, float]] = deque(maxlen=8)
        self.start_ts = time.monotonic()

    def record(self, nbytes: int, elapsed: float) -> None:
        if elapsed > 0 and nbytes > 0:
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


def _report_progress(
    stats: dict[str, object],
    speed: _SpeedTracker,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
) -> None:
    if on_progress is None:
        return
    processed = int(stats.get("fetched_ok", 0)) + int(stats.get("skipped_cached", 0))
    payload = dict(stats)
    payload["net_kbps"] = speed.net_kbps()
    payload["pages_per_min"] = speed.pages_per_min(processed)
    on_progress(payload)


def canonicalize_url(url: str, strip_query: bool = False) -> str:
    parsed = urlparse(url.strip())
    if strip_query:
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))


def extract_matching_links(
    html: str,
    base_url: str,
    pattern: re.Pattern[str],
    strip_query: bool = False,
) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    found: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        raw_href = urljoin(base_url, a["href"])
        href = canonicalize_url(raw_href, strip_query=strip_query)
        if href in seen:
            continue
        if pattern.search(href):
            seen.add(href)
            found.append(href)
    return found


def _slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def _bank_slug(bank: dict) -> str:
    return str(bank.get("ubank_slug") or _slugify(bank["name_en"]))


def _load_banks(banks_config: Path | str, bank_ids: Optional[list[str]] = None) -> list[dict]:
    with open(banks_config, "r", encoding="utf-8") as f:
        banks = yaml.safe_load(f).get("banks", [])
    if bank_ids:
        wanted = {b.upper() for b in bank_ids}
        banks = [b for b in banks if b["id"].upper() in wanted]
    return banks


def _fetch_and_cache_url(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    url: str,
    source: str,
    bank_hint: Optional[str],
    query_tag: str,
    stats: dict[str, object],
    speed: _SpeedTracker,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    on_log: Optional[Callable[[str, str], None]] = None,
) -> bool:
    if _should_stop(stop_check, pause_check):
        return False

    fetch_key = f"live:{url}"
    if cache.has_fetch_key(fetch_key):
        stats["skipped_cached"] = int(stats["skipped_cached"]) + 1
        stats["current_action"] = f"{source}: cache ({bank_hint or '-'})"
        _report_progress(stats, speed, on_progress)
        return True

    stats["current_action"] = f"{source}: {bank_hint or '-'}"
    res, route = _fetch_with_escalation(fetcher, url, resilient_opts, on_log)
    speed.record(res.bytes_received, res.elapsed_sec)
    if route not in ("http", ""):
        stats["via_" + route] = int(stats.get("via_" + route, 0)) + 1
    cache.save_page(
        RawPageRecord(
            fetch_key=fetch_key,
            original_url=url,
            source=source,
            bank_hint=bank_hint,
            query_tag=query_tag,
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=res.status_code,
            raw_html=res.text,
            fetched_at=utc_now_iso(),
            error=res.error,
        )
    )
    if res.error:
        stats["failed"] = int(stats["failed"]) + 1
        stats["last_error"] = res.error
    else:
        stats["fetched_ok"] = int(stats["fetched_ok"]) + 1
    _report_progress(stats, speed, on_progress)
    return True


def _fetch_and_cache_batch(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    links: list[tuple[str, str]],
    source: str,
    bank_hint: Optional[str],
    stats: dict[str, object],
    speed: _SpeedTracker,
    parallel_opts: Optional[dict] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    on_log: Optional[Callable[[str, str], None]] = None,
) -> bool:
    """Fetch many detail pages, overlapping distinct hosts where enabled.

    Returns False if the run was aborted. Falls back to the sequential path when
    parallelism is off, when a browser is in use (one driver, one tab), or when
    escalation is needed — escalation re-reads via the archive and must stay
    serialized to avoid tripping Wayback's rate limit.
    """
    opts = parallel_opts or {}
    workers = int(opts.get("workers", 1) or 1)
    use_parallel = (
        opts.get("enabled")
        and workers > 1
        and isinstance(fetcher, HttpFetcher)
        and len(links) > 1
    )

    if not use_parallel:
        for u, qurl in links:
            if not _fetch_and_cache_url(
                cache, fetcher, u, source, bank_hint, qurl, stats, speed,
                on_progress, stop_check, pause_check, resilient_opts, on_log,
            ):
                return False
        return True

    # Only URLs not already cached need the network.
    pending = [(u, q) for u, q in links if not cache.has_fetch_key(f"live:{u}")]
    cached_n = len(links) - len(pending)
    if cached_n:
        stats["skipped_cached"] = int(stats["skipped_cached"]) + cached_n
    if not pending:
        _report_progress(stats, speed, on_progress)
        return True
    if _should_stop(stop_check, pause_check):
        return False

    qmap = dict(pending)
    stats["current_action"] = f"{source}: {bank_hint or '-'} (x{workers})"
    _report_progress(stats, speed, on_progress)

    results = fetch_many(
        [u for u, _ in pending],
        max_workers=workers,
        min_delay=float(opts.get("min_delay", 1.0)),
        max_delay=float(opts.get("max_delay", 2.0)),
        timeout=float(opts.get("timeout", 25.0)),
        max_retries=int(opts.get("max_retries", 2)),
        stop_check=stop_check,
    )

    needs_escalation: list[tuple[str, str]] = []
    for item in results:
        res = item.result
        # SQLite writes stay on this thread; the pool only parallelises network I/O.
        if res.error or not res.text:
            needs_escalation.append((item.url, qmap.get(item.url, "")))
            continue
        speed.record(res.bytes_received, res.elapsed_sec)
        cache.save_page(
            RawPageRecord(
                fetch_key=f"live:{item.url}",
                original_url=item.url,
                source=source,
                bank_hint=bank_hint,
                query_tag=qmap.get(item.url, ""),
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=res.status_code,
                raw_html=res.text,
                fetched_at=utc_now_iso(),
                error=None,
            )
        )
        stats["fetched_ok"] = int(stats["fetched_ok"]) + 1
    _report_progress(stats, speed, on_progress)

    # Anything the fast path could not get is retried one-at-a-time through the
    # escalation ladder, which may reach for the archive.
    for u, qurl in needs_escalation:
        if not _fetch_and_cache_url(
            cache, fetcher, u, source, bank_hint, qurl, stats, speed,
            on_progress, stop_check, pause_check, resilient_opts, on_log,
        ):
            return False
    return True


def _fetch_with_escalation(
    fetcher: HttpFetcher | BrowserFetcher,
    url: str,
    resilient_opts: Optional[dict],
    on_log: Optional[Callable[[str, str], None]] = None,
):
    """Fetch a URL, escalating past blocks when escalation is enabled.

    Returns (FetchResult, route). Route is "http" for a normal direct fetch.
    """
    opts = resilient_opts or {}
    if not opts.get("enabled") or not isinstance(fetcher, HttpFetcher):
        return fetcher.get(url), "http"

    host = urlparse(url).netloc.lower()
    pacer = opts.get("pacer")
    if pacer is not None:
        pacer.wait(host)
    outcome = fetch_resilient(
        url=url,
        http_fetcher=fetcher,
        browser_fetcher=opts.get("browser"),
        allow_wayback=bool(opts.get("allow_wayback", True)),
        allow_browser=bool(opts.get("allow_browser", False)),
        from_year=int(opts.get("from_year", 2016)),
        to_year=int(opts.get("to_year", 2026)),
        host_hint=host,
        on_log=on_log,
    )
    return outcome.result, outcome.route


def _collect_paginated_links(
    fetcher: HttpFetcher | BrowserFetcher,
    page_urls: list[str],
    pattern: re.Pattern[str],
    strip_query: bool,
    max_links: int,
    stats: dict[str, object],
    speed: _SpeedTracker,
    action_label: str,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    on_log: Optional[Callable[[str, str], None]] = None,
) -> list[tuple[str, str]]:
    collected: list[tuple[str, str]] = []
    seen: set[str] = set()
    for page_url in page_urls:
        if _should_stop(stop_check, pause_check):
            break
        stats["current_action"] = action_label
        _report_progress(stats, speed, on_progress)
        res, _route = _fetch_with_escalation(fetcher, page_url, resilient_opts, on_log)
        speed.record(res.bytes_received, res.elapsed_sec)
        if res.error or not res.text:
            stats["failed"] = int(stats["failed"]) + 1
            if res.error:
                stats["last_error"] = res.error
            break
        links = extract_matching_links(res.text, page_url, pattern, strip_query=strip_query)
        new_links = [u for u in links if u not in seen]
        if not new_links:
            break
        for u in new_links:
            seen.add(u)
            collected.append((u, page_url))
            if len(collected) >= max_links:
                return collected
    return collected


def _scrape_ubank(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    banks: list[dict],
    bank_ids_filtered: bool,
    ubank_groups: list[str],
    max_per_bank: int,
    max_pages: int,
    stats: dict[str, object],
    speed: _SpeedTracker,
    resume_from_checkpoint: bool = True,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    parallel_opts: Optional[dict] = None,
) -> None:
    adapter = BOARD_ADAPTERS["ubank"]
    if bank_ids_filtered:
        for bank in banks:
            if _should_stop(stop_check, pause_check):
                return
            bid = bank["id"]
            slug = bank.get("ubank_slug")
            if not slug:
                continue
            task_key = f"ubank:{bid}"
            if resume_from_checkpoint and cache.is_task_done("live", task_key):
                stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                _emit(f"[resume] Skipping completed task {task_key}", "info", on_log)
                _report_progress(stats, speed, on_progress)
                continue

            bank_links: list[tuple[str, str]] = []
            seen: set[str] = set()
            for group in ubank_groups:
                if _should_stop(stop_check, pause_check) or len(bank_links) >= max_per_bank:
                    break
                page_urls = [
                    f"https://ub.com.vn/viec-lam?ngan-hang={slug}&nhom={group}&trang={p}"
                    for p in range(1, max_pages + 1)
                ]
                hits = _collect_paginated_links(
                    fetcher=fetcher,
                    page_urls=page_urls,
                    pattern=adapter.job_link_regex,
                    strip_query=adapter.strip_query,
                    max_links=max_per_bank - len(bank_links),
                    stats=stats,
                    speed=speed,
                    action_label=f"ubank: {bid} ({group})",
                    on_progress=on_progress,
                    stop_check=stop_check,
                    pause_check=pause_check,
                    resilient_opts=resilient_opts,
                    on_log=on_log,
                )
                for u, qurl in hits:
                    if u not in seen:
                        seen.add(u)
                        bank_links.append((u, qurl))
            stats["discovered_links"] = int(stats["discovered_links"]) + len(bank_links)
            _emit(f"[ubank] {bid}: discovered {len(bank_links)} IT/Ops links", "info", on_log)
            if not _fetch_and_cache_batch(
                cache, fetcher, bank_links, "ubank", bid, stats, speed,
                parallel_opts, on_progress, stop_check, pause_check, resilient_opts, on_log,
            ):
                return
            cache.mark_task_done("live", task_key, len(bank_links))
            stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
            _report_progress(stats, speed, on_progress)
            if low_resource_mode:
                gc.collect()
    else:
        for group in ubank_groups:
            if _should_stop(stop_check, pause_check):
                return
            task_key = f"ubank:group:{group}"
            if resume_from_checkpoint and cache.is_task_done("live", task_key):
                stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                _emit(f"[resume] Skipping completed task {task_key}", "info", on_log)
                _report_progress(stats, speed, on_progress)
                continue

            page_urls = [
                f"https://ub.com.vn/viec-lam?nhom={group}&trang={p}"
                for p in range(1, max_pages + 1)
            ]
            hits = _collect_paginated_links(
                fetcher=fetcher,
                page_urls=page_urls,
                pattern=adapter.job_link_regex,
                strip_query=adapter.strip_query,
                max_links=max_per_bank * max(1, len(banks) // 2),
                stats=stats,
                speed=speed,
                action_label=f"ubank: {group}",
                on_progress=on_progress,
                stop_check=stop_check,
                pause_check=pause_check,
                resilient_opts=resilient_opts,
                on_log=on_log,
            )
            stats["discovered_links"] = int(stats["discovered_links"]) + len(hits)
            _emit(f"[ubank] group={group}: discovered {len(hits)} links", "info", on_log)
            if not _fetch_and_cache_batch(
                cache, fetcher, hits, "ubank", None, stats, speed,
                parallel_opts, on_progress, stop_check, pause_check, resilient_opts, on_log,
            ):
                return
            cache.mark_task_done("live", task_key, len(hits))
            stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
            _report_progress(stats, speed, on_progress)
            if low_resource_mode:
                gc.collect()


def _scrape_vietnamworks(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    banks: list[dict],
    max_per_bank: int,
    max_pages: int,
    stats: dict[str, object],
    speed: _SpeedTracker,
    resume_from_checkpoint: bool = True,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    parallel_opts: Optional[dict] = None,
) -> None:
    if not isinstance(fetcher, HttpFetcher):
        _emit("[vietnamworks] skipping JSON API under --use-browser mode", "warning", on_log)
        stats["completed_tasks"] = int(stats["completed_tasks"]) + len(banks)
        _report_progress(stats, speed, on_progress)
        return

    for bank in banks:
        if _should_stop(stop_check, pause_check):
            return
        bid = bank["id"]
        task_key = f"vietnamworks:{bid}"
        if resume_from_checkpoint and cache.is_task_done("live", task_key):
            stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
            _emit(f"[resume] Skipping completed task {task_key}", "info", on_log)
            _report_progress(stats, speed, on_progress)
            continue

        if bid in ("MBB", "TPB", "LPB"):
            query_term = str(bank.get("ubank_slug") or bank["name_en"])
        elif bid in ("ACB", "SHB", "MSB", "OCB", "VIB"):
            query_term = bid
        else:
            query_term = bank["name_en"]

        collected_count = 0
        aborted = False
        for page in range(max_pages):
            if _should_stop(stop_check, pause_check):
                aborted = True
                break
            if collected_count >= max_per_bank:
                break
            stats["current_action"] = f"vietnamworks: {bid} (p.{page + 1})"
            _report_progress(stats, speed, on_progress)
            res = fetcher.post_json(
                VNW_SEARCH_ENDPOINT,
                payload={"query": query_term, "hitsPerPage": min(50, max_per_bank), "page": page},
                extra_headers=VNW_HEADERS,
            )
            speed.record(res.bytes_received, res.elapsed_sec)
            if res.error or not res.text:
                stats["failed"] = int(stats["failed"]) + 1
                if res.error:
                    stats["last_error"] = res.error
                aborted = True
                break
            try:
                body = json.loads(res.text)
            except json.JSONDecodeError:
                stats["failed"] = int(stats["failed"]) + 1
                stats["last_error"] = "invalid_json"
                aborted = True
                break

            items = body.get("data") or []
            if not items:
                break

            for item in items:
                if collected_count >= max_per_bank:
                    break
                raw_job_url = item.get("jobUrl") or f"https://www.vietnamworks.com/job-{item.get('jobId')}-jv"
                job_url = canonicalize_url(str(raw_job_url), strip_query=True)
                stats["discovered_links"] = int(stats["discovered_links"]) + 1
                collected_count += 1
                fetch_key = f"live:{job_url}"
                if cache.has_fetch_key(fetch_key):
                    stats["skipped_cached"] = int(stats["skipped_cached"]) + 1
                    continue
                cache.save_page(
                    RawPageRecord(
                        fetch_key=fetch_key,
                        original_url=job_url,
                        source="vietnamworks",
                        bank_hint=bid,
                        query_tag=f"vnw_api:{query_term}",
                        wayback_timestamp=None,
                        wayback_digest=None,
                        status_code=200,
                        raw_html=json.dumps(item, ensure_ascii=False),
                        fetched_at=utc_now_iso(),
                        error=None,
                    )
                )
                stats["fetched_ok"] = int(stats["fetched_ok"]) + 1
            _report_progress(stats, speed, on_progress)

            meta = body.get("meta") or {}
            nb_pages = int(meta.get("nbPages") or 1)
            if page + 1 >= nb_pages:
                break

        _emit(f"[vietnamworks] {bid} ({query_term}): processed {collected_count} items", "info", on_log)
        if not aborted:
            cache.mark_task_done("live", task_key, collected_count)
        stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
        _report_progress(stats, speed, on_progress)
        if low_resource_mode:
            gc.collect()


def _scrape_html_board(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    board_name: str,
    banks: list[dict],
    max_per_bank: int,
    max_pages: int,
    stats: dict[str, object],
    speed: _SpeedTracker,
    resume_from_checkpoint: bool = True,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    parallel_opts: Optional[dict] = None,
) -> None:
    adapter = BOARD_ADAPTERS[board_name]
    for bank in banks:
        if _should_stop(stop_check, pause_check):
            return
        bid = bank["id"]
        if board_name == "itviec":
            slug = bank.get("itviec_slug")
            if not slug:
                continue
            page_urls = [
                f"https://itviec.com/companies/{slug}" if p == 1 else f"https://itviec.com/companies/{slug}?page={p}"
                for p in range(1, max_pages + 1)
            ]
        elif board_name == "topcv":
            slug = _bank_slug(bank)
            page_urls = [
                f"https://www.topcv.vn/tim-viec-lam-{slug}"
                if p == 1
                else f"https://www.topcv.vn/tim-viec-lam-{slug}?page={p}"
                for p in range(1, max_pages + 1)
            ]
        elif board_name == "careerviet":
            slug = _bank_slug(bank)
            page_urls = [
                f"https://careerviet.vn/viec-lam/{slug}-k-vi.html"
                if p == 1
                else f"https://careerviet.vn/viec-lam/{slug}-k-trang-{p}-vi.html"
                for p in range(1, max_pages + 1)
            ]
        else:
            continue

        task_key = f"{board_name}:{bid}"
        if resume_from_checkpoint and cache.is_task_done("live", task_key):
            stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
            _emit(f"[resume] Skipping completed task {task_key}", "info", on_log)
            _report_progress(stats, speed, on_progress)
            continue

        hits = _collect_paginated_links(
            fetcher=fetcher,
            page_urls=page_urls,
            pattern=adapter.job_link_regex,
            strip_query=adapter.strip_query,
            max_links=max_per_bank,
            stats=stats,
            speed=speed,
            action_label=f"{board_name}: {bid}",
            on_progress=on_progress,
            stop_check=stop_check,
            pause_check=pause_check,
            resilient_opts=resilient_opts,
            on_log=on_log,
        )
        stats["discovered_links"] = int(stats["discovered_links"]) + len(hits)
        _emit(f"[{board_name}] {bid}: discovered {len(hits)} links", "info", on_log)
        if not _fetch_and_cache_batch(
            cache, fetcher, hits, board_name, bid, stats, speed,
            parallel_opts, on_progress, stop_check, pause_check, resilient_opts, on_log,
        ):
            return
        cache.mark_task_done("live", task_key, len(hits))
        stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
        _report_progress(stats, speed, on_progress)
        if low_resource_mode:
            gc.collect()


def _scrape_bank_portals(
    cache: RawCache,
    fetcher: HttpFetcher | BrowserFetcher,
    banks: list[dict],
    max_per_bank: int,
    max_pages: int,
    stats: dict[str, object],
    speed: _SpeedTracker,
    resume_from_checkpoint: bool = True,
    low_resource_mode: bool = False,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
    resilient_opts: Optional[dict] = None,
    parallel_opts: Optional[dict] = None,
) -> None:
    for bank in banks:
        if _should_stop(stop_check, pause_check):
            return
        bid = bank["id"]
        portal = bank.get("portal_scraper")
        if not portal:
            continue
        ptype = portal.get("type", "")
        base_url = portal.get("base_url", "")
        pattern = PORTAL_LINK_PATTERNS.get(ptype)
        if not pattern or not base_url:
            continue

        task_key = f"bank_portal:{bid}"
        if resume_from_checkpoint and cache.is_task_done("live", task_key):
            stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
            _emit(f"[resume] Skipping completed task {task_key}", "info", on_log)
            _report_progress(stats, speed, on_progress)
            continue

        if ptype == "sap_rmk":
            step = int(portal.get("page_step", 25))
            sep = "&" if "?" in base_url else "?"
            page_urls = [f"{base_url}{sep}startrow={p * step}" for p in range(max_pages)]
        elif ptype == "acb":
            page_urls = [base_url if p == 0 else f"{base_url}?page={p + 1}" for p in range(max_pages)]
        elif ptype == "shb":
            page_urls = [base_url]
        elif ptype == "ssb":
            page_urls = [f"{base_url}?page={p + 1}" for p in range(max_pages)]
        else:
            page_urls = [base_url]

        hits = _collect_paginated_links(
            fetcher=fetcher,
            page_urls=page_urls,
            pattern=pattern,
            strip_query=False,
            max_links=max_per_bank,
            stats=stats,
            speed=speed,
            action_label=f"bank_portal: {bid}",
            on_progress=on_progress,
            stop_check=stop_check,
            pause_check=pause_check,
            resilient_opts=resilient_opts,
            on_log=on_log,
        )
        stats["discovered_links"] = int(stats["discovered_links"]) + len(hits)
        _emit(f"[bank_portal] {bid} ({ptype}): discovered {len(hits)} links", "info", on_log)
        if not _fetch_and_cache_batch(
            cache, fetcher, hits, "bank_portal", bid, stats, speed,
            parallel_opts, on_progress, stop_check, pause_check, resilient_opts, on_log,
        ):
            return
        cache.mark_task_done("live", task_key, len(hits))
        stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
        _report_progress(stats, speed, on_progress)
        if low_resource_mode:
            gc.collect()


def _count_live_tasks(
    sources: list[str],
    banks: list[dict],
    bank_ids_filtered: bool,
    ubank_groups: list[str],
) -> int:
    total = 0
    for src in sources:
        if src == "ubank":
            total += (
                len([b for b in banks if b.get("ubank_slug")])
                if bank_ids_filtered
                else len(ubank_groups)
            )
        elif src in ("vietnamworks", "topcv", "careerviet"):
            total += len(banks)
        elif src == "itviec":
            total += len([b for b in banks if b.get("itviec_slug")])
        elif src == "bank_portals":
            total += len([b for b in banks if b.get("portal_scraper")])
    return total


def scrape_live_sources(
    db_path: Path | str,
    banks_config: Path | str,
    sources: list[str],
    bank_ids: Optional[list[str]] = None,
    use_browser: bool = False,
    headless: bool = False,
    profile_dir: Optional[Path | str] = None,
    max_jobs_per_bank_per_source: int = 40,
    max_pages: int = 2,
    min_delay: float = 1.0,
    max_delay: float = 2.0,
    timeout: float = 25.0,
    max_retries: int = 3,
    ubank_groups: Optional[list[str]] = None,
    resume_from_checkpoint: bool = True,
    low_resource_mode: bool = False,
    escalate_blocked: bool = True,
    parallel_workers: int = DEFAULT_MAX_WORKERS,
    allow_wayback_fallback: bool = True,
    allow_browser_fallback: bool = False,
    from_year: int = 2016,
    to_year: int = 2026,
    host_min_interval: float = 2.0,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> dict[str, object]:
    """
    Scrapes verified live Vietnamese job boards & official bank portals and caches raw HTML/JSON.
    Skips already-cached URLs and supports task-level checkpoint resumption.

    When `escalate_blocked` is set, a URL that a site refuses (Cloudflare challenge,
    403/429, invalid TLS certificate, captcha interstitial) is retried through the
    public Wayback archive, and optionally through a visible browser where the
    operator can clear an interactive challenge once per profile.
    """
    banks = _load_banks(banks_config, bank_ids=bank_ids)
    active_ubank_groups = list(ubank_groups) if ubank_groups else list(UBANK_IT_OPS_GROUPS)
    bank_ids_filtered = bool(bank_ids)

    total_tasks = _count_live_tasks(sources, banks, bank_ids_filtered, active_ubank_groups)
    speed = _SpeedTracker()
    stats: dict[str, object] = {
        "discovered_links": 0,
        "fetched_ok": 0,
        "skipped_cached": 0,
        "failed": 0,
        "completed_tasks": 0,
        "total_tasks": total_tasks,
        "current_action": "",
        "last_error": "",
    }
    _report_progress(stats, speed, on_progress)

    if _should_stop(stop_check, pause_check):
        return stats

    fetcher_ctx = (
        BrowserFetcher(
            headless=headless,
            profile_dir=profile_dir,
            min_delay=min_delay,
            max_delay=max_delay,
        )
        if use_browser
        else HttpFetcher(
            min_delay=min_delay,
            max_delay=max_delay,
            timeout=timeout,
            max_retries=max_retries,
        )
    )

    # A browser is only built if escalation may actually need one; starting Chrome
    # is expensive, so it stays lazy until a site genuinely demands a human.
    escalation_browser: Optional[BrowserFetcher] = None
    if escalate_blocked and allow_browser_fallback and not use_browser:
        escalation_browser = BrowserFetcher(
            headless=headless,
            profile_dir=profile_dir,
            min_delay=min_delay,
            max_delay=max_delay,
        )

    # Concurrency across distinct hosts; each host stays serialized with its full
    # delay, so the load any single site sees is unchanged (measured 11x faster
    # over 8 bank hosts, 8/8 successful, on 2026-12-06).
    parallel_opts = {
        "enabled": parallel_workers > 1,
        "workers": max(1, int(parallel_workers)),
        "min_delay": min_delay,
        "max_delay": max_delay,
        "timeout": timeout,
        "max_retries": max_retries,
    }
    if parallel_workers > 1:
        _emit(
            f"[parallel] {parallel_workers} workers across distinct hosts "
            f"(per-host delay {min_delay}-{max_delay}s preserved)",
            "info",
            on_log,
        )

    resilient_opts = {
        "enabled": bool(escalate_blocked),
        "allow_wayback": bool(allow_wayback_fallback),
        "allow_browser": bool(allow_browser_fallback),
        "browser": escalation_browser,
        "from_year": from_year,
        "to_year": to_year,
        "pacer": HostPacer(min_interval_sec=host_min_interval),
    }
    if escalate_blocked:
        _emit(
            f"[resilient] escalation on (wayback={allow_wayback_fallback}, "
            f"browser={allow_browser_fallback}); known-hard hosts: "
            f"{', '.join(sorted(set(KNOWN_HARD_HOSTS)))}",
            "info",
            on_log,
        )

    with RawCache(db_path) as cache, fetcher_ctx as fetcher:
        for src in sources:
            if _should_stop(stop_check, pause_check):
                break
            if src == "ubank":
                _scrape_ubank(
                    cache=cache,
                    fetcher=fetcher,
                    banks=banks,
                    bank_ids_filtered=bank_ids_filtered,
                    ubank_groups=active_ubank_groups,
                    max_per_bank=max_jobs_per_bank_per_source,
                    max_pages=max_pages,
                    stats=stats,
                    speed=speed,
                    resume_from_checkpoint=resume_from_checkpoint,
                    low_resource_mode=low_resource_mode,
                    on_log=on_log,
                    on_progress=on_progress,
                    stop_check=stop_check,
                    pause_check=pause_check,
                    resilient_opts=resilient_opts,
                    parallel_opts=parallel_opts,
                )
            elif src == "vietnamworks":
                _scrape_vietnamworks(
                    cache=cache,
                    fetcher=fetcher,
                    banks=banks,
                    max_per_bank=max_jobs_per_bank_per_source,
                    max_pages=max_pages,
                    stats=stats,
                    speed=speed,
                    resume_from_checkpoint=resume_from_checkpoint,
                    low_resource_mode=low_resource_mode,
                    on_log=on_log,
                    on_progress=on_progress,
                    stop_check=stop_check,
                    pause_check=pause_check,
                    resilient_opts=resilient_opts,
                    parallel_opts=parallel_opts,
                )
            elif src in ("topcv", "careerviet", "itviec"):
                _scrape_html_board(
                    cache=cache,
                    fetcher=fetcher,
                    board_name=src,
                    banks=banks,
                    max_per_bank=max_jobs_per_bank_per_source,
                    max_pages=max_pages,
                    stats=stats,
                    speed=speed,
                    resume_from_checkpoint=resume_from_checkpoint,
                    low_resource_mode=low_resource_mode,
                    on_log=on_log,
                    on_progress=on_progress,
                    stop_check=stop_check,
                    pause_check=pause_check,
                    resilient_opts=resilient_opts,
                    parallel_opts=parallel_opts,
                )
            elif src == "bank_portals":
                _scrape_bank_portals(
                    cache=cache,
                    fetcher=fetcher,
                    banks=banks,
                    max_per_bank=max_jobs_per_bank_per_source,
                    max_pages=max_pages,
                    stats=stats,
                    speed=speed,
                    resume_from_checkpoint=resume_from_checkpoint,
                    low_resource_mode=low_resource_mode,
                    on_log=on_log,
                    on_progress=on_progress,
                    stop_check=stop_check,
                    pause_check=pause_check,
                    resilient_opts=resilient_opts,
                    parallel_opts=parallel_opts,
                )
            else:
                _emit(f"[WARN] Unknown live source '{src}' skipped.", "warning", on_log)

    if escalation_browser is not None:
        escalation_browser.close()

    return stats
