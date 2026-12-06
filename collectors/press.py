"""Press / news collector for bank IT-recruitment and fintech signals (2016-2026).

Why this source exists: Wayback coverage of Vietnamese job boards before 2019 is
thin to absent (measured 2026-12-05 for 2016-2018: careerviet 0 snapshots,
ub.com.vn 0, topcv 196, itviec 300). Press archives, by contrast, reach back
reliably, and Google News RSS honours `after:`/`before:` operators, so we can
sweep bank x year deterministically.

Two query families:
  1. Google News RSS, one query per (bank, year) - the historical backbone.
  2. Publisher RSS feeds (CafeF, VnExpress, VietnamBiz, Dan Tri, ...) - current
     coverage, verified reachable on 2026-12-05.

Articles are cached raw into the same `raw_pages` table with source `press:*`,
so the offline processor stays the single place that parses anything.
"""

from __future__ import annotations

import gc
import re
import time
import urllib.parse as up
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

import yaml

from storage.cache import RawCache, RawPageRecord, utc_now_iso

from .fetcher import HttpFetcher
from .resilient import HostPacer

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
ATOM_NS = "{http://www.w3.org/2005/Atom}"

# Publisher feeds verified returning items on 2026-12-05.
# (tinnhanhchungkhoan and thoibaonganhang returned 404 and are omitted.)
PUBLISHER_FEEDS: list[tuple[str, str]] = [
    ("cafef", "https://cafef.vn/tai-chinh-ngan-hang.rss"),
    ("vnexpress_kinhdoanh", "https://vnexpress.net/rss/kinh-doanh.rss"),
    ("vnexpress_sohoa", "https://vnexpress.net/rss/so-hoa.rss"),
    ("dantri_kinhdoanh", "https://dantri.com.vn/rss/kinh-doanh.rss"),
    ("thanhnien_kinhte", "https://thanhnien.vn/rss/kinh-te.rss"),
    ("tuoitre_kinhdoanh", "https://tuoitre.vn/rss/kinh-doanh.rss"),
    ("vietnamnet_kinhdoanh", "https://vietnamnet.vn/rss/kinh-doanh.rss"),
    ("vietnambiz_taichinh", "https://vietnambiz.vn/tai-chinh.rss"),
    ("baodautu_tcnh", "https://baodautu.vn/tai-chinh-ngan-hang.rss"),
]

# Query templates per bank-year. Kept few and specific: broad queries return
# mostly marketing noise that the recruitment-marker gate would discard anyway.
QUERY_TEMPLATES: list[str] = [
    '{bank} tuyển dụng "công nghệ thông tin"',
    '{bank} tuyển dụng IT OR "nhân sự công nghệ"',
    '{bank} "chuyển đổi số" nhân sự OR tuyển dụng',
    '{bank} fintech OR "ngân hàng số" hợp tác OR triển khai',
    # Fintech-domain specific: these surface vendor/partnership articles that the
    # generic recruitment queries miss, which is where the keyword signal lives.
    '{bank} "ví điện tử" OR ekyc OR "open banking" triển khai',
    '{bank} "core banking" OR "trung tâm dữ liệu" OR cloud đầu tư',
    '{bank} "trí tuệ nhân tạo" OR AI OR blockchain ứng dụng',
    '{bank} tuyển "kỹ sư" OR "lập trình viên" OR developer',
]


@dataclass
class PressItem:
    title: str
    link: str
    published: str
    publisher: str
    summary: str


def _text(el: Optional[ET.Element]) -> str:
    if el is None:
        return ""
    return re.sub(r"<[^>]+>", " ", "".join(el.itertext())).strip()


def parse_rss(xml_bytes: bytes) -> list[PressItem]:
    """Parse RSS 2.0 or Atom into PressItems, tolerating leading junk/BOM."""
    if not xml_bytes:
        return []
    start = xml_bytes.find(b"<?xml")
    if start > 0:
        xml_bytes = xml_bytes[start:]
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        # Some Vietnamese publishers declare the wrong encoding in the prologue.
        try:
            root = ET.fromstring(re.sub(rb'encoding="[^"]+"', b'encoding="utf-8"', xml_bytes, count=1))
        except ET.ParseError:
            return []

    out: list[PressItem] = []
    for item in root.findall(".//item"):
        out.append(
            PressItem(
                title=_text(item.find("title")),
                link=_text(item.find("link")),
                published=_text(item.find("pubDate")),
                publisher=_text(item.find("source")) or _text(item.find("author")),
                summary=_text(item.find("description")),
            )
        )
    for entry in root.findall(f".//{ATOM_NS}entry"):
        link_el = entry.find(f"{ATOM_NS}link")
        out.append(
            PressItem(
                title=_text(entry.find(f"{ATOM_NS}title")),
                link=(link_el.get("href") if link_el is not None else "") or "",
                published=_text(entry.find(f"{ATOM_NS}updated")),
                publisher=_text(entry.find(f"{ATOM_NS}author")),
                summary=_text(entry.find(f"{ATOM_NS}summary")),
            )
        )
    return [i for i in out if i.title and i.link]


def _load_banks(banks_config: Path | str, bank_ids: Optional[list[str]] = None) -> list[dict]:
    with open(banks_config, "r", encoding="utf-8") as f:
        banks = (yaml.safe_load(f) or {}).get("banks", [])
    if bank_ids:
        wanted = {b.upper() for b in bank_ids}
        banks = [b for b in banks if b["id"].upper() in wanted]
    return banks


def google_news_url(query: str, year: Optional[int] = None) -> str:
    """Google News RSS search URL, optionally constrained to one calendar year."""
    q = query
    if year is not None:
        q = f"{query} after:{year}-01-01 before:{year + 1}-01-01"
    params = up.urlencode({"q": q, "hl": "vi", "gl": "VN", "ceid": "VN:vi"})
    return f"{GOOGLE_NEWS_RSS}?{params}"


def _emit(msg: str, level: str, on_log: Optional[Callable[[str, str], None]]) -> None:
    if on_log is not None:
        on_log(msg, level)
    else:
        print(msg, flush=True)


def _should_stop(
    stop_check: Optional[Callable[[], bool]],
    pause_check: Optional[Callable[[], None]],
) -> bool:
    if pause_check is not None:
        pause_check()
    return bool(stop_check and stop_check())


def _store_items(
    cache: RawCache,
    items: Iterable[PressItem],
    source: str,
    bank_hint: Optional[str],
    query_tag: str,
    stats: dict[str, object],
) -> int:
    """Cache each article's RSS metadata. Full-text fetch is a separate, optional pass."""
    stored = 0
    for it in items:
        fetch_key = f"press:{it.link}"
        if cache.has_fetch_key(fetch_key):
            stats["skipped_cached"] = int(stats["skipped_cached"]) + 1
            continue
        # Stored as a small HTML document so the existing parser path handles it.
        doc = (
            "<html><head>"
            f'<meta name="press-published" content="{it.published}">'
            f'<meta name="press-publisher" content="{it.publisher}">'
            f"<title>{it.title}</title></head><body>"
            f"<h1>{it.title}</h1><div class='press-summary'>{it.summary}</div>"
            f"<a class='press-link' href='{it.link}'>{it.link}</a>"
            "</body></html>"
        )
        cache.save_page(
            RawPageRecord(
                fetch_key=fetch_key,
                original_url=it.link,
                source=source,
                bank_hint=bank_hint,
                query_tag=query_tag,
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=200,
                raw_html=doc,
                fetched_at=utc_now_iso(),
                error=None,
            )
        )
        stored += 1
        stats["fetched_ok"] = int(stats["fetched_ok"]) + 1
    return stored


def scrape_press_sources(
    db_path: Path | str,
    banks_config: Path | str,
    bank_ids: Optional[list[str]] = None,
    from_year: int = 2016,
    to_year: int = 2026,
    use_google_news: bool = True,
    use_publisher_feeds: bool = True,
    max_templates: int = 4,
    min_delay: float = 1.2,
    max_delay: float = 2.5,
    timeout: float = 30.0,
    max_retries: int = 3,
    host_min_interval: float = 2.0,
    low_resource_mode: bool = False,
    resume_from_checkpoint: bool = True,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    pause_check: Optional[Callable[[], None]] = None,
) -> dict[str, object]:
    """Collect press articles per (bank, year) plus publisher feeds into raw cache."""
    banks = _load_banks(banks_config, bank_ids=bank_ids)
    years = list(range(from_year, to_year + 1))
    templates = QUERY_TEMPLATES[: max(1, max_templates)]

    total_tasks = 0
    if use_google_news:
        total_tasks += len(banks) * len(years)
    if use_publisher_feeds:
        total_tasks += len(PUBLISHER_FEEDS)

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

    def report() -> None:
        if on_progress is not None:
            on_progress(dict(stats))

    report()
    pacer = HostPacer(min_interval_sec=host_min_interval)

    with RawCache(db_path) as cache, HttpFetcher(
        min_delay=min_delay, max_delay=max_delay, timeout=timeout, max_retries=max_retries
    ) as fetcher:
        if use_google_news:
            for bank in banks:
                if _should_stop(stop_check, pause_check):
                    return stats
                bid = bank["id"]
                bank_name = bank.get("name_en") or bid
                for year in years:
                    if _should_stop(stop_check, pause_check):
                        return stats
                    task_key = f"press:gnews:{bid}:{year}"
                    if resume_from_checkpoint and cache.is_task_done("press", task_key):
                        stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                        report()
                        continue

                    found_this_task = 0
                    for tmpl in templates:
                        if _should_stop(stop_check, pause_check):
                            return stats
                        query = tmpl.format(bank=f'"{bank_name}"')
                        stats["current_action"] = f"press/gnews: {bid} {year}"
                        report()
                        pacer.wait("news.google.com")
                        res = fetcher.get(google_news_url(query, year=year))
                        if res.error or not res.text:
                            stats["failed"] = int(stats["failed"]) + 1
                            if res.error:
                                stats["last_error"] = res.error
                            continue
                        items = parse_rss(res.text.encode("utf-8", errors="ignore"))
                        stats["discovered_links"] = int(stats["discovered_links"]) + len(items)
                        found_this_task += _store_items(
                            cache, items, f"press:gnews", bid, f"{year}|{query}", stats
                        )

                    cache.mark_task_done("press", task_key, found_this_task)
                    stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                    _emit(f"[press] {bid} {year}: stored {found_this_task} articles", "info", on_log)
                    report()
                    if low_resource_mode:
                        gc.collect()

        if use_publisher_feeds:
            for feed_name, feed_url in PUBLISHER_FEEDS:
                if _should_stop(stop_check, pause_check):
                    return stats
                task_key = f"press:feed:{feed_name}"
                # Publisher feeds are a rolling window, so they are re-read each run
                # (unlike bank-year queries, whose historical result set is fixed).
                stats["current_action"] = f"press/feed: {feed_name}"
                report()
                pacer.wait(up.urlparse(feed_url).netloc)
                res = fetcher.get(feed_url)
                if res.error or not res.text:
                    stats["failed"] = int(stats["failed"]) + 1
                    if res.error:
                        stats["last_error"] = res.error
                    stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                    report()
                    continue
                items = parse_rss(res.text.encode("utf-8", errors="ignore"))
                stats["discovered_links"] = int(stats["discovered_links"]) + len(items)
                stored = _store_items(
                    cache, items, f"press:{feed_name}", None, feed_url, stats
                )
                cache.mark_task_done("press", task_key, stored)
                stats["completed_tasks"] = int(stats["completed_tasks"]) + 1
                _emit(f"[press] feed {feed_name}: stored {stored} articles", "info", on_log)
                report()
                if low_resource_mode:
                    gc.collect()

    return stats


if __name__ == "__main__":
    # Offline self-check: `python -m collectors.press`
    sample = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Techcombank tuyen dung 1000 nhan su cong nghe</title>
        <link>https://example.com/a</link>
        <pubDate>Mon, 21 Nov 2016 08:00:00 GMT</pubDate>
        <source>CafeF</source>
        <description>&lt;p&gt;Ngan hang day manh chuyen doi so&lt;/p&gt;</description>
      </item>
      <item><title>No link item</title><link></link></item>
    </channel></rss>"""
    items = parse_rss(sample)
    assert len(items) == 1, items
    assert items[0].title.startswith("Techcombank"), items[0]
    assert items[0].publisher == "CafeF"
    assert "chuyen doi so" in items[0].summary, items[0].summary
    assert parse_rss(b"") == []
    assert parse_rss(b"not xml at all") == []

    u = google_news_url('"Techcombank" tuyen dung', year=2017)
    assert "after%3A2017-01-01" in u and "before%3A2018-01-01" in u, u
    assert "hl=vi" in u and "ceid=VN%3Avi" in u
    assert "after" not in google_news_url("x")

    print("press self-check: OK")
    print(f"  parsed: {items[0].title[:50]}... [{items[0].published}]")
