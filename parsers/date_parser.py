from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional, Tuple

# Accepted publication years. Widened from 2019-2027 to cover the 2016-2026 study range
# (plus a small forward margin so late-2027+ captures are not silently dropped).
YEAR_RE = r"20(?:1[6-9]|2[0-9])"

ISO_DATE_RE = re.compile(rf"(?<!\d)({YEAR_RE})[-/](\d{{1,2}})[-/](\d{{1,2}})(?!\d)")
DMY_DATE_RE = re.compile(rf"(?<!\d)(\d{{1,2}})[/\-.](\d{{1,2}})[/\-.]({YEAR_RE})(?!\d)")

POSTED_CONTEXT_RE = re.compile(
    r"(?:ngày\s*đăng|đăng\s*tuyển|cập\s*nhật|posted\s*(?:on|date)?|updated\s*(?:on)?|date\s*posted)"
    rf"[\s:]*(\d{{1,2}}[/\-.]\d{{1,2}}[/\-.]{YEAR_RE}|{YEAR_RE}[-/]\d{{1,2}}[-/]\d{{1,2}})",
    re.IGNORECASE,
)

DEADLINE_CONTEXT_RE = re.compile(
    r"(?:hạn\s*nộp(?:\s*hồ\s*sơ)?|hết\s*hạn|deadline|valid\s*through|expired?\s*date)"
    rf"[\s:]*(\d{{1,2}}[/\-.]\d{{1,2}}[/\-.]{YEAR_RE}|{YEAR_RE}[-/]\d{{1,2}}[-/]\d{{1,2}})",
    re.IGNORECASE,
)

RELATIVE_VI_RE = re.compile(
    r"\b(?:(hôm\s*nay|hôm\s*qua)|(\d+)\s*(ngày|tuần|tháng|giờ)\s*trước)\b",
    re.IGNORECASE,
)
RELATIVE_EN_RE = re.compile(
    r"\b(\d+)\s*(day|days|week|weeks|month|months|hour|hours)\s*ago\b",
    re.IGNORECASE,
)


def parse_rfc822_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse an RSS/RFC-822 pubDate, e.g. 'Mon, 21 Nov 2016 08:00:00 GMT'.

    Vietnamese publishers also emit 2-digit years ('Sat, 05 Dec 26 20:16:52 +0700')
    and US-style '12/5/2026 10:09:00 PM', which email.utils handles or falls through
    to the generic token parsers.
    """
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    return dt.replace(tzinfo=None)


def parse_wayback_timestamp(ts: Optional[str]) -> Optional[datetime]:
    if not ts or len(ts) < 8:
        return None
    try:
        return datetime.strptime(ts[:8], "%Y%m%d")
    except ValueError:
        return None


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    val = value.strip()
    m = ISO_DATE_RE.search(val)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m2 = DMY_DATE_RE.search(val)
    if m2:
        try:
            return datetime(int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
        except ValueError:
            pass
    return None


def _parse_any_date_token(token: str) -> Optional[datetime]:
    m_iso = ISO_DATE_RE.search(token)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_dmy = DMY_DATE_RE.search(token)
    if m_dmy:
        try:
            return datetime(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None
    return None


def extract_posted_date(
    jsonld_date: Optional[str],
    text: str,
    wayback_timestamp: Optional[str] = None,
    fetched_at: Optional[str] = None,
    rfc822_date: Optional[str] = None,
) -> Tuple[Optional[str], Optional[int], str]:
    """
    Returns (posted_date_iso 'YYYY-MM-DD', posted_year, date_source).
    Priority:
      0. RSS/RFC-822 pubDate (press records)
      1. JSON-LD datePosted
      2. Explicit Vietnamese/English 'posted/updated' label in text
      3. Relative date ('3 ngày trước') anchored to wayback_timestamp or fetched_at
      4. Deadline date minus 30 days
      5. Wayback snapshot capture timestamp
      6. Scrape timestamp (only if live)
    """
    # Explicit RSS publication timestamp beats everything: it is the publisher's own date.
    rss_dt = parse_rfc822_datetime(rfc822_date)
    if rss_dt:
        return rss_dt.strftime("%Y-%m-%d"), rss_dt.year, "rss_pubdate"

    dt = parse_iso_datetime(jsonld_date)
    if dt:
        return dt.strftime("%Y-%m-%d"), dt.year, "jsonld"

    m_post = POSTED_CONTEXT_RE.search(text or "")
    if m_post:
        dt = _parse_any_date_token(m_post.group(1))
        if dt:
            return dt.strftime("%Y-%m-%d"), dt.year, "text_posted"

    ref_dt = parse_wayback_timestamp(wayback_timestamp) or parse_iso_datetime(fetched_at)
    if ref_dt and text:
        m_rel_vi = RELATIVE_VI_RE.search(text)
        if m_rel_vi:
            if m_rel_vi.group(1):
                delta_days = 0 if "nay" in m_rel_vi.group(1).lower() else 1
            else:
                qty = int(m_rel_vi.group(2))
                unit = m_rel_vi.group(3).lower()
                mult = {"giờ": 0, "ngày": 1, "tuần": 7, "tháng": 30}.get(unit, 1)
                delta_days = qty * mult
            est = ref_dt - timedelta(days=delta_days)
            return est.strftime("%Y-%m-%d"), est.year, "relative_text"

        m_rel_en = RELATIVE_EN_RE.search(text)
        if m_rel_en:
            qty = int(m_rel_en.group(1))
            unit = m_rel_en.group(2).lower()
            if "hour" in unit:
                delta_days = 0
            elif "week" in unit:
                delta_days = qty * 7
            elif "month" in unit:
                delta_days = qty * 30
            else:
                delta_days = qty
            est = ref_dt - timedelta(days=delta_days)
            return est.strftime("%Y-%m-%d"), est.year, "relative_text"

    m_dl = DEADLINE_CONTEXT_RE.search(text or "")
    if m_dl:
        dt = _parse_any_date_token(m_dl.group(1))
        if dt:
            est = dt - timedelta(days=30)
            return est.strftime("%Y-%m-%d"), est.year, "deadline_minus_30d"

    wb_dt = parse_wayback_timestamp(wayback_timestamp)
    if wb_dt:
        return wb_dt.strftime("%Y-%m-%d"), wb_dt.year, "wayback_capture"

    fetch_dt = parse_iso_datetime(fetched_at)
    if fetch_dt:
        return fetch_dt.strftime("%Y-%m-%d"), fetch_dt.year, "scrape_time"

    return None, None, "unknown"
