from __future__ import annotations

import random
import ssl
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover
    cffi_requests = None

import httpx

DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}

_CA_BUNDLE_CACHE: Optional[str] = None


def system_ca_bundle() -> Optional[str]:
    """Path to a CA bundle that includes the OS trust store, or None.

    curl_cffi bundles its own CA list and cannot read the Windows certificate
    store, so several Vietnamese bank portals (which chain through an
    intermediate CA only present in the OS store) fail with
    'unable to get local issuer certificate' even though the certificate is
    perfectly valid -- httpx, which uses the OS store, fetches them fine.

    We export the OS trust store to a PEM file and point curl at it. This keeps
    certificate verification fully enabled; it only gives curl the same trust
    anchors the operating system already trusts. We never disable verification,
    which would expose the operator to traffic interception.
    """
    global _CA_BUNDLE_CACHE
    if _CA_BUNDLE_CACHE is not None:
        return _CA_BUNDLE_CACHE or None

    pems: list[str] = []
    enum_certificates = getattr(ssl, "enum_certificates", None)
    if enum_certificates is not None:  # Windows only
        for store in ("ROOT", "CA"):
            try:
                for cert, enc, _trust in enum_certificates(store):
                    if enc == "x509_asn":
                        pems.append(ssl.DER_cert_to_PEM_cert(cert))
            except Exception:
                continue

    if not pems:
        try:
            import certifi

            _CA_BUNDLE_CACHE = certifi.where()
            return _CA_BUNDLE_CACHE
        except ImportError:
            _CA_BUNDLE_CACHE = ""
            return None

    try:
        bundle = Path(tempfile.gettempdir()) / "bank_job_scraper_ca.pem"
        bundle.write_text("".join(pems), encoding="ascii")
        _CA_BUNDLE_CACHE = str(bundle)
    except OSError:
        _CA_BUNDLE_CACHE = ""
    return _CA_BUNDLE_CACHE or None

BOT_CHALLENGE_MARKERS = (
    "cf-turnstile",
    "challenges.cloudflare.com",
    "g-recaptcha",
    "hcaptcha.com",
    "verify you are human",
    "checking your browser before accessing",
)


@dataclass
class FetchResult:
    url: str
    status_code: Optional[int]
    text: Optional[str]
    error: Optional[str] = None
    bytes_received: int = 0
    elapsed_sec: float = 0.0


def looks_like_bot_challenge(html: Optional[str]) -> bool:
    if not html:
        return False
    lower = html[:8000].lower()
    return any(marker in lower for marker in BOT_CHALLENGE_MARKERS)


class HttpFetcher:
    """HTTP client with Chrome TLS impersonation (curl_cffi), retries, and polite delays."""

    def __init__(
        self,
        min_delay: float = 1.0,
        max_delay: float = 2.0,
        timeout: float = 30.0,
        max_retries: int = 3,
    ):
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.timeout = timeout
        self.max_retries = max_retries
        self._last_request_ts = 0.0

        if cffi_requests is not None:
            ca_bundle = system_ca_bundle()
            session_kwargs = {"impersonate": "chrome"}
            if ca_bundle:
                session_kwargs["verify"] = ca_bundle
            self._cffi_session = cffi_requests.Session(**session_kwargs)
            self._httpx_client = None
        else:
            self._cffi_session = None
            self._httpx_client = httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                headers={
                    **DEFAULT_HEADERS,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                },
            )

    def close(self) -> None:
        if self._cffi_session is not None:
            self._cffi_session.close()
        if self._httpx_client is not None:
            self._httpx_client.close()

    def __enter__(self) -> "HttpFetcher":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _sleep_polite(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        target = random.uniform(self.min_delay, self.max_delay)
        if elapsed < target:
            time.sleep(target - elapsed)
        self._last_request_ts = time.monotonic()

    def _request_with_retry(
        self,
        method: str,
        url: str,
        params: Optional[dict[str, str]] = None,
        json_payload: Optional[dict[str, Any]] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> FetchResult:
        last_err: Optional[str] = None
        headers = {**DEFAULT_HEADERS, **(extra_headers or {})}
        for attempt in range(1, self.max_retries + 1):
            self._sleep_polite()
            t0 = time.monotonic()
            try:
                if self._cffi_session is not None:
                    if method == "POST":
                        resp = self._cffi_session.post(
                            url,
                            params=params,
                            json=json_payload,
                            headers=headers,
                            timeout=self.timeout,
                        )
                    else:
                        resp = self._cffi_session.get(
                            url,
                            params=params,
                            headers=headers,
                            timeout=self.timeout,
                        )
                    status = resp.status_code
                    body = resp.text
                else:
                    assert self._httpx_client is not None
                    if method == "POST":
                        resp = self._httpx_client.post(
                            url,
                            params=params,
                            json=json_payload,
                            headers=headers,
                        )
                    else:
                        resp = self._httpx_client.get(url, params=params, headers=headers)
                    status = resp.status_code
                    body = resp.text

                elapsed = max(0.001, time.monotonic() - t0)
                raw_content = getattr(resp, "content", None)
                nbytes = len(raw_content) if raw_content is not None else len((body or "").encode("utf-8", errors="ignore"))

                if status in (429, 500, 502, 503, 504):
                    last_err = f"HTTP {status}"
                    backoff = min(30.0, (2 ** attempt) + random.uniform(0.5, 2.0))
                    time.sleep(backoff)
                    continue

                if status >= 400:
                    return FetchResult(
                        url=url,
                        status_code=status,
                        text=None,
                        error=f"HTTP {status}",
                        bytes_received=nbytes,
                        elapsed_sec=elapsed,
                    )

                return FetchResult(
                    url=url,
                    status_code=status,
                    text=body,
                    error=None,
                    bytes_received=nbytes,
                    elapsed_sec=elapsed,
                )
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                time.sleep(min(15.0, 2 ** attempt))

        return FetchResult(url=url, status_code=None, text=None, error=last_err or "request_failed")

    def get(
        self,
        url: str,
        params: Optional[dict[str, str]] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> FetchResult:
        return self._request_with_retry("GET", url, params=params, extra_headers=extra_headers)

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        extra_headers: Optional[dict[str, str]] = None,
    ) -> FetchResult:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            **(extra_headers or {}),
        }
        return self._request_with_retry("POST", url, json_payload=payload, extra_headers=headers)


class BrowserFetcher:
    """
    Optional SeleniumBase UC browser fetcher for JS-rendered live job boards.
    Intended to run with a visible window + persistent profile so the user can
    complete any interactive login/verification manually if a site requests it.
    """

    def __init__(
        self,
        headless: bool = False,
        profile_dir: Optional[Path | str] = None,
        min_delay: float = 2.0,
        max_delay: float = 4.0,
    ):
        self.headless = headless
        self.profile_dir = str(profile_dir) if profile_dir else None
        self.min_delay = min_delay
        self.max_delay = max_delay
        self._driver = None

    def _ensure_driver(self):
        if self._driver is None:
            from seleniumbase import Driver  # lazy import so HTTP-only runs don't require Chrome

            kwargs = {"uc": True, "headless": self.headless}
            if self.profile_dir:
                Path(self.profile_dir).mkdir(parents=True, exist_ok=True)
                kwargs["user_data_dir"] = self.profile_dir
            self._driver = Driver(**kwargs)
        return self._driver

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None

    def __enter__(self) -> "BrowserFetcher":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def get(self, url: str, wait_seconds: float = 3.0) -> FetchResult:
        driver = self._ensure_driver()
        time.sleep(random.uniform(self.min_delay, self.max_delay))
        try:
            driver.get(url)
            time.sleep(wait_seconds)
            html = driver.page_source
            if looks_like_bot_challenge(html):
                return FetchResult(
                    url=url,
                    status_code=403,
                    text=None,
                    error="bot_or_captcha_challenge_detected",
                )
            return FetchResult(url=url, status_code=200, text=html, error=None)
        except Exception as exc:
            return FetchResult(url=url, status_code=None, text=None, error=f"{type(exc).__name__}: {exc}")
