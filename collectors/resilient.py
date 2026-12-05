"""Escalation ladder for sources that block plain HTTP requests.

Measured against the live sites on 2026-12-05:

    topcv.vn                    HTTP 403 + challenges.cloudflare.com
    itviec.com                  TLS error: server certificate not within validity
    tuyendung.bidv.com.vn       HTTP 200 but captcha markers in body
    careers.mbbank.com.vn       HTTP 404 (wrong host; tuyendung.mbbank.com.vn works)
    ubank / careerviet / vietnamworks / VCB / TCB / ACB / SHB / SSB / VPB   OK

Rungs, cheapest first. Each is a *legitimate* access route, not an attack:

  1. HTTP + Chrome TLS impersonation (curl_cffi)  - what HttpFetcher already does.
  2. Wayback Machine snapshot of the same URL      - public archive; the canonical
     way to read a page whose live host refuses automated clients. Also the only
     route for 2016-2018 content that no longer exists live.
  3. Real browser (SeleniumBase UC), visible       - the operator can solve an
     interactive challenge once per profile; the session persists.

What this module deliberately does NOT do:
  - It does not disable TLS verification. For itviec the certificate chain is
    genuinely broken, so we route via Wayback instead of turning off the check
    that protects the operator from a man-in-the-middle.
  - It does not solve CAPTCHAs programmatically, rotate IPs, or forge
    credentials. When a site insists on a human, a human is asked (rung 3).
  - It honours robots/ToS-level intent by keeping per-host pacing and stopping
    after repeated refusals rather than hammering.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .fetcher import BrowserFetcher, FetchResult, HttpFetcher, looks_like_bot_challenge

CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
WAYBACK_RAW_URL = "https://web.archive.org/web/{timestamp}id_/{original_url}"

# Hosts known to refuse plain HTTP; start higher on the ladder to avoid a wasted
# request. Verified live on 2026-12-05.
KNOWN_HARD_HOSTS: dict[str, str] = {
    "topcv.vn": "cloudflare_challenge",
    "www.topcv.vn": "cloudflare_challenge",
    "itviec.com": "tls_cert_invalid",
    "www.itviec.com": "tls_cert_invalid",
    "tuyendung.bidv.com.vn": "captcha_markers",
}

BLOCK_STATUS = (401, 403, 405, 406, 409, 418, 429, 503)


@dataclass
class AccessOutcome:
    """Result of a laddered fetch, carrying which rung finally worked."""

    result: FetchResult
    route: str  # "http" | "wayback" | "browser" | "failed"
    attempts: list[str]
    blocked_reason: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.result.text) and not self.result.error


def classify_block(res: FetchResult) -> str:
    """Name the reason a response looks like a refusal, or '' when it looks fine."""
    err = (res.error or "").lower()
    if "certificate" in err or "ssl" in err or "tls" in err:
        return "tls_cert_invalid"
    if res.status_code in BLOCK_STATUS:
        return f"http_{res.status_code}"
    if looks_like_bot_challenge(res.text):
        return "bot_challenge_body"
    if res.error:
        return "network_error"
    if res.text is not None and len(res.text) < 600:
        # A 200 with almost no body is usually an interstitial, not a job page.
        return "suspiciously_empty"
    return ""


def wayback_latest_snapshot(
    fetcher: HttpFetcher,
    url: str,
    from_year: int = 2016,
    to_year: int = 2026,
    prefer_latest: bool = True,
) -> Optional[tuple[str, str]]:
    """Find one archived snapshot (timestamp, original_url) for a URL, or None."""
    params = {
        "url": url,
        "from": f"{from_year}0101",
        "to": f"{to_year}1231",
        "output": "json",
        "fl": "timestamp,original",
        "filter": "statuscode:200",
        "collapse": "digest",
        "limit": "-3" if prefer_latest else "3",  # negative = newest first
    }
    res = fetcher.get(CDX_ENDPOINT, params=params)
    if res.error or not res.text or not res.text.lstrip().startswith("["):
        return None
    try:
        rows = json.loads(res.text)
    except json.JSONDecodeError:
        return None
    if len(rows) < 2:
        return None
    ts, orig = rows[-1][0], rows[-1][1]
    return str(ts), str(orig)


def fetch_via_wayback(
    fetcher: HttpFetcher,
    url: str,
    from_year: int = 2016,
    to_year: int = 2026,
) -> FetchResult:
    """Read a page through the public Wayback archive instead of the live host."""
    snap = wayback_latest_snapshot(fetcher, url, from_year=from_year, to_year=to_year)
    if snap is None:
        return FetchResult(url=url, status_code=None, text=None, error="no_wayback_snapshot")
    ts, orig = snap
    return fetcher.get(WAYBACK_RAW_URL.format(timestamp=ts, original_url=orig))


def fetch_resilient(
    url: str,
    http_fetcher: HttpFetcher,
    browser_fetcher: Optional[BrowserFetcher] = None,
    allow_wayback: bool = True,
    allow_browser: bool = False,
    from_year: int = 2016,
    to_year: int = 2026,
    host_hint: str = "",
    on_log: Optional[Callable[[str, str], None]] = None,
) -> AccessOutcome:
    """Fetch `url`, escalating through the ladder only as far as needed."""

    def log(msg: str, lvl: str = "info") -> None:
        if on_log is not None:
            on_log(msg, lvl)

    attempts: list[str] = []
    hard = KNOWN_HARD_HOSTS.get(host_hint.lower()) if host_hint else None

    # Rung 1: plain HTTP with Chrome TLS impersonation. Skipped for hosts already
    # known to refuse it, so we do not burn a guaranteed-failing request.
    if hard is None:
        attempts.append("http")
        res = http_fetcher.get(url)
        reason = classify_block(res)
        if not reason:
            return AccessOutcome(result=res, route="http", attempts=attempts)
        log(f"[resilient] {url[:70]} blocked ({reason}); escalating", "warning")
    else:
        reason = hard
        log(f"[resilient] {host_hint} known-hard ({hard}); skipping direct HTTP", "info")

    # Rung 2: public archive.
    if allow_wayback:
        attempts.append("wayback")
        wb = fetch_via_wayback(http_fetcher, url, from_year=from_year, to_year=to_year)
        if wb.text and not wb.error and not looks_like_bot_challenge(wb.text):
            log(f"[resilient] served from Wayback: {url[:70]}", "success")
            return AccessOutcome(
                result=wb, route="wayback", attempts=attempts, blocked_reason=reason
            )

    # Rung 3: real browser, where a human can clear an interactive challenge once.
    if allow_browser and browser_fetcher is not None:
        attempts.append("browser")
        br = browser_fetcher.get(url)
        if br.text and not br.error:
            log(f"[resilient] served from browser: {url[:70]}", "success")
            return AccessOutcome(
                result=br, route="browser", attempts=attempts, blocked_reason=reason
            )

    return AccessOutcome(
        result=FetchResult(
            url=url, status_code=None, text=None, error=f"all_routes_failed:{reason}"
        ),
        route="failed",
        attempts=attempts,
        blocked_reason=reason,
    )


class HostPacer:
    """Per-host minimum spacing, so one slow/strict host cannot be hammered.

    `HttpFetcher` paces globally; this adds a per-host floor, which matters once
    many sources are interleaved in a single run.
    """

    def __init__(self, min_interval_sec: float = 2.0):
        self.min_interval = min_interval_sec
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        now = time.monotonic()
        prev = self._last.get(host, 0.0)
        gap = now - prev
        if prev and gap < self.min_interval:
            time.sleep(self.min_interval - gap)
        self._last[host] = time.monotonic()


if __name__ == "__main__":
    # Offline self-check of the decision logic: `python -m collectors.resilient`
    assert classify_block(FetchResult("u", 403, None, error="HTTP 403")) == "http_403"
    assert classify_block(FetchResult("u", None, None, error="certificate expired")) == (
        "tls_cert_invalid"
    )
    assert classify_block(
        FetchResult("u", 200, "<html>challenges.cloudflare.com</html>" + "x" * 900)
    ) == "bot_challenge_body"
    assert classify_block(FetchResult("u", 200, "x" * 50)) == "suspiciously_empty"
    assert classify_block(FetchResult("u", 200, "<html>" + "ok" * 900 + "</html>")) == ""
    assert KNOWN_HARD_HOSTS["www.topcv.vn"] == "cloudflare_challenge"

    # Timer granularity means sleep() can undershoot slightly, so allow a margin.
    pacer = HostPacer(min_interval_sec=0.20)
    t0 = time.monotonic()
    pacer.wait("a.com")
    pacer.wait("a.com")
    same_host_gap = time.monotonic() - t0
    assert same_host_gap >= 0.15, f"pacer did not space same-host calls: {same_host_gap}"
    t1 = time.monotonic()
    pacer.wait("b.com")
    assert time.monotonic() - t1 < 0.15, "pacer should not delay a different host"

    print("resilient self-check: OK")
