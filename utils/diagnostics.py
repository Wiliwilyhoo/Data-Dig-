from __future__ import annotations

import importlib.metadata
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from collectors.fetcher import HttpFetcher

REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)")


def parse_requirements(req_path: Path | str) -> list[str]:
    """Parse base distribution names from a requirements.txt file."""
    path = Path(req_path)
    if not path.exists():
        return []
    packages: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = REQ_NAME_RE.match(line)
        if m:
            packages.append(m.group(1))
    return packages


def check_requirements(req_path: Path | str) -> tuple[list[str], list[str]]:
    """Return (installed, missing) package names listed in requirements.txt."""
    installed: list[str] = []
    missing: list[str] = []
    for pkg in parse_requirements(req_path):
        try:
            importlib.metadata.version(pkg)
            installed.append(pkg)
        except importlib.metadata.PackageNotFoundError:
            missing.append(pkg)
    return installed, missing


def install_requirements(
    req_path: Path | str,
    on_line: Optional[Callable[[str], None]] = None,
) -> tuple[bool, str]:
    """Run pip install -r requirements.txt in the active Python environment."""
    path = Path(req_path)
    if not path.exists():
        return False, f"File not found: {path}"

    cmd = [sys.executable, "-m", "pip", "install", "-r", str(path)]
    last_lines: list[str] = []
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            clean = line.rstrip()
            if clean:
                last_lines.append(clean)
                if len(last_lines) > 20:
                    last_lines.pop(0)
                if on_line is not None:
                    on_line(clean)
        rc = proc.wait()
        summary = last_lines[-1] if last_lines else f"pip exited with code {rc}"
        return rc == 0, summary
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def format_friendly_error(raw_error: str, i18n) -> str:
    """Translate raw network/OS/scraper exceptions into clear, actionable guidance."""
    err_str = str(raw_error or "").strip()
    low = err_str.lower()

    if any(
        k in low
        for k in (
            "getaddrinfo failed",
            "could not resolve host",
            "nameresolutionerror",
            "network is unreachable",
            "failed to establish a new connection",
            "connection refused",
        )
    ):
        return i18n.t("err_offline", raw=err_str)

    if any(k in low for k in ("timed out", "timeout", "readtimeout", "connecttimeout")):
        return i18n.t("err_timeout", raw=err_str)

    if any(k in low for k in ("429", "too many requests", "rate limit")):
        return i18n.t("err_rate_limit", raw=err_str)

    if any(
        k in low
        for k in ("403", "bot_or_captcha_challenge", "cloudflare", "captcha", "turnstile")
    ):
        return i18n.t("err_blocked", raw=err_str)

    if any(k in low for k in ("permissionerror", "permission denied", "errno 13", "being used by another process")):
        return i18n.t("err_file_locked", raw=err_str)

    if any(k in low for k in ("ssl", "certificate")):
        return i18n.t("err_ssl", raw=err_str)

    return i18n.t("err_generic", raw=err_str)


NETWORK_TEST_TARGETS: list[dict[str, object]] = [
    {
        "source": "ubank",
        "label": "U&Bank",
        "method": "GET",
        "url": "https://ub.com.vn/viec-lam",
    },
    {
        "source": "vietnamworks",
        "label": "VietnamWorks API",
        "method": "POST_JSON",
        "url": "https://ms.vietnamworks.com/job-search/v1.0/search",
        "payload": {"query": "Vietcombank", "hitsPerPage": 5, "page": 0},
        "extra_headers": {
            "Origin": "https://www.vietnamworks.com",
            "Referer": "https://www.vietnamworks.com/",
        },
    },
    {
        "source": "topcv",
        "label": "TopCV",
        "method": "GET",
        "url": "https://www.topcv.vn/tim-viec-lam-vietcombank",
    },
    {
        "source": "careerviet",
        "label": "CareerViet",
        "method": "GET",
        "url": "https://careerviet.vn/viec-lam/vietcombank-k-vi.html",
    },
    {
        "source": "itviec",
        "label": "ITviec",
        "method": "GET",
        "url": "https://itviec.com/companies/vietcombank",
    },
    {
        "source": "bank_portals",
        "label": "Bank Portals (VCB)",
        "method": "GET",
        "url": "https://tuyendung.vietcombank.com.vn/search/?q=",
    },
    {
        "source": "wayback",
        "label": "Wayback Machine CDX",
        "method": "GET",
        "url": "https://web.archive.org/cdx/search/cdx?url=ub.com.vn/viec-lam/*&output=json&limit=1",
    },
]


def test_network_connection(
    timeout: float = 8.0,
    on_result: Optional[Callable[[dict[str, object]], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    targets: Optional[list[dict[str, object]]] = None,
) -> dict[str, object]:
    """Connectivity & latency probe across every configured job board and Wayback CDX."""
    targets_list = list(targets) if targets is not None else NETWORK_TEST_TARGETS
    total_count = len(targets_list)
    results: list[dict[str, object]] = []
    ok_count = 0
    failed_count = 0
    ok_kbps_samples: list[float] = []
    ok_latency_samples: list[int] = []
    start_ts = time.monotonic()

    with HttpFetcher(min_delay=0.0, max_delay=0.0, timeout=timeout, max_retries=1) as fetcher:
        for idx, target in enumerate(targets_list):
            if stop_check is not None and stop_check():
                break

            source = str(target.get("source", ""))
            label = str(target.get("label", source))
            method = str(target.get("method", "GET")).upper()
            url = str(target.get("url", ""))
            extra_headers = target.get("extra_headers")
            headers_arg = dict(extra_headers) if isinstance(extra_headers, dict) else None

            if on_progress is not None:
                cur_avg = round(sum(ok_kbps_samples) / len(ok_kbps_samples), 1) if ok_kbps_samples else 0.0
                on_progress(
                    {
                        "completed_tasks": idx,
                        "total_tasks": total_count,
                        "fetched_ok": ok_count,
                        "skipped_cached": 0,
                        "failed": failed_count,
                        "net_kbps": cur_avg,
                        "pages_per_min": 0.0,
                        "current_action": f"{label} ({url})",
                        "last_error": "",
                    }
                )

            t0 = time.monotonic()
            if method == "POST_JSON":
                raw_payload = target.get("payload")
                payload_arg = dict(raw_payload) if isinstance(raw_payload, dict) else {}
                res = fetcher.post_json(url, payload=payload_arg, extra_headers=headers_arg)
            else:
                res = fetcher.get(url, extra_headers=headers_arg)

            elapsed = max(0.001, res.elapsed_sec or (time.monotonic() - t0))
            status_ok = res.status_code is None or res.status_code < 400
            item_ok = (not res.error) and status_ok and bool(res.text)
            nbytes = res.bytes_received or len((res.text or "").encode("utf-8", errors="ignore"))
            kbps = round((nbytes / 1024.0) / elapsed, 1) if item_ok else 0.0
            latency_ms = round(elapsed * 1000.0)
            if item_ok:
                err_str = ""
                ok_count += 1
                ok_kbps_samples.append(kbps)
                ok_latency_samples.append(latency_ms)
            else:
                err_str = (
                    res.error
                    or (f"HTTP {res.status_code}" if res.status_code and res.status_code >= 400 else "empty_response")
                )
                failed_count += 1

            item: dict[str, object] = {
                "source": source,
                "label": label,
                "url": url,
                "ok": item_ok,
                "status_code": res.status_code,
                "latency_ms": latency_ms,
                "kbps": kbps,
                "bytes_received": nbytes,
                "error": err_str,
            }
            results.append(item)
            if on_result is not None:
                on_result(item)

            if on_progress is not None:
                done = len(results)
                total_elapsed = max(1.0, time.monotonic() - start_ts)
                cur_avg = round(sum(ok_kbps_samples) / len(ok_kbps_samples), 1) if ok_kbps_samples else 0.0
                on_progress(
                    {
                        "completed_tasks": done,
                        "total_tasks": total_count,
                        "fetched_ok": ok_count,
                        "skipped_cached": 0,
                        "failed": failed_count,
                        "net_kbps": cur_avg,
                        "pages_per_min": round((done / total_elapsed) * 60.0, 1),
                        "current_action": f"{label} ({'OK' if item_ok else err_str})",
                        "last_error": "",
                    }
                )

    avg_kbps = round(sum(ok_kbps_samples) / len(ok_kbps_samples), 1) if ok_kbps_samples else 0.0
    avg_latency_ms = round(sum(ok_latency_samples) / len(ok_latency_samples)) if ok_latency_samples else 0
    first_ok = next((r for r in results if r["ok"]), None)
    last_err = next((str(r["error"]) for r in results if not r["ok"] and r["error"]), "")

    return {
        "ok": ok_count > 0,
        "ok_count": ok_count,
        "total_count": total_count,
        "avg_kbps": avg_kbps,
        "avg_latency_ms": avg_latency_ms,
        "results": results,
        "aborted": bool(stop_check is not None and stop_check()),
        "url": first_ok["url"] if first_ok else (str(targets_list[0]["url"]) if targets_list else ""),
        "status_code": first_ok["status_code"] if first_ok else (results[-1]["status_code"] if results else None),
        "latency_ms": avg_latency_ms,
        "kbps": avg_kbps,
        "bytes_received": sum(int(r["bytes_received"]) for r in results),
        "error": last_err if ok_count == 0 else "",
    }
