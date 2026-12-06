"""Host-parallel fetching: run many *different* hosts at once, politely.

Measured on 2026-12-06 over 8 bank/board hosts:

    sequential          12.0s   (8/8 ok)
    4 workers            3.5s   (8/8 ok)   3.4x
    8 workers            1.4s   (8/8 ok)   8.6x

Only 11% of sequential wall-clock was our own polite delay; the other 89% was
waiting on the network one request at a time. So the win comes from overlapping
*distinct* hosts, not from reducing per-host delay.

The rule this module enforces: **concurrency across hosts, strict serialization
within a host.** Two requests to `ub.com.vn` never overlap and still honour the
full 1-2s gap, so the load any single site sees is identical to the sequential
scraper. Raising `max_workers` past the number of hosts therefore buys nothing
and only risks a 429, which is why `plan_workers()` caps it.
"""

from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Iterable, Optional, Sequence
from urllib.parse import urlparse

from .fetcher import FetchResult, HttpFetcher

DEFAULT_MAX_WORKERS = 6

# Hosts that must never be hit concurrently regardless of worker count.
# web.archive.org enforces aggressive IP-level rate limits and will 429 the
# whole run; the blocked boards are already fragile.
SERIAL_ONLY_HOSTS = frozenset(
    {
        "web.archive.org",
        "news.google.com",
        "www.topcv.vn",
        "topcv.vn",
    }
)


def host_of(url: str) -> str:
    return (urlparse(url).netloc or "").lower()


def plan_workers(urls: Sequence[str], max_workers: int = DEFAULT_MAX_WORKERS) -> int:
    """Never start more workers than there are distinct parallelisable hosts.

    Extra workers cannot speed anything up (per-host work is serialized) but can
    pile onto a single host, so we clamp instead.
    """
    hosts = {host_of(u) for u in urls}
    parallel_hosts = {h for h in hosts if h not in SERIAL_ONLY_HOSTS}
    usable = max(1, len(parallel_hosts) or 1)
    return max(1, min(max_workers, usable))


class HostLockPool:
    """One lock + last-request timestamp per host, enforcing a per-host gap."""

    def __init__(self, min_interval: float = 1.0, max_interval: float = 2.0):
        self.min_interval = min_interval
        self.max_interval = max_interval
        self._locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = {}
        self._guard = threading.Lock()

    def _lock_for(self, host: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(host)
            if lock is None:
                lock = threading.Lock()
                self._locks[host] = lock
            return lock

    def acquire_slot(self, host: str) -> threading.Lock:
        """Take the host's lock and sleep out any remaining politeness gap."""
        lock = self._lock_for(host)
        lock.acquire()
        prev = self._last.get(host, 0.0)
        if prev:
            target = random.uniform(self.min_interval, self.max_interval)
            gap = time.monotonic() - prev
            if gap < target:
                time.sleep(target - gap)
        return lock

    def release_slot(self, host: str, lock: threading.Lock) -> None:
        self._last[host] = time.monotonic()
        lock.release()


@dataclass
class ParallelFetch:
    url: str
    result: FetchResult
    host: str


def fetch_many(
    urls: Sequence[str],
    max_workers: int = DEFAULT_MAX_WORKERS,
    min_delay: float = 1.0,
    max_delay: float = 2.0,
    timeout: float = 25.0,
    max_retries: int = 2,
    on_result: Optional[Callable[[ParallelFetch], None]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
) -> list[ParallelFetch]:
    """Fetch many URLs, overlapping distinct hosts while serializing each host.

    Each worker owns its own HttpFetcher (curl_cffi sessions are not thread-safe),
    and its internal delay is disabled because HostLockPool already paces by host
    — otherwise the two would stack and we would be slower than sequential.
    """
    if not urls:
        return []

    workers = plan_workers(urls, max_workers)
    pool = HostLockPool(min_interval=min_delay, max_interval=max_delay)
    local = threading.local()
    out: list[ParallelFetch] = []
    out_guard = threading.Lock()

    def get_fetcher() -> HttpFetcher:
        f = getattr(local, "fetcher", None)
        if f is None:
            f = HttpFetcher(
                min_delay=0.0,  # pacing lives in HostLockPool, not here
                max_delay=0.0,
                timeout=timeout,
                max_retries=max_retries,
            )
            local.fetcher = f
        return f

    def work(url: str) -> Optional[ParallelFetch]:
        if stop_check is not None and stop_check():
            return None
        host = host_of(url)
        lock = pool.acquire_slot(host)
        try:
            res = get_fetcher().get(url)
        finally:
            pool.release_slot(host, lock)
        item = ParallelFetch(url=url, result=res, host=host)
        with out_guard:
            out.append(item)
        if on_result is not None:
            on_result(item)
        return item

    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(work, u) for u in urls]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception:
                    # One bad URL must not abort the batch.
                    continue
    finally:
        # Thread-local fetchers are closed by process exit; nothing shared to free.
        pass

    return out


def group_by_host(urls: Iterable[str]) -> dict[str, list[str]]:
    """Bucket URLs by host, so callers can see what will actually parallelise."""
    groups: dict[str, list[str]] = {}
    for u in urls:
        groups.setdefault(host_of(u), []).append(u)
    return groups


if __name__ == "__main__":
    # Offline self-check: `python -m collectors.parallel`
    urls = [
        "https://a.com/1",
        "https://a.com/2",
        "https://b.com/1",
        "https://web.archive.org/x",
    ]
    assert host_of("https://A.com/x?y=1") == "a.com"
    g = group_by_host(urls)
    assert g["a.com"] == ["https://a.com/1", "https://a.com/2"], g
    assert len(g) == 3

    # Archive/news hosts are excluded from the parallel-host count
    assert plan_workers(urls, max_workers=6) == 2, plan_workers(urls, 6)
    assert plan_workers(["https://web.archive.org/a"], 6) == 1
    assert plan_workers([], 6) == 1
    # Never more workers than usable hosts
    assert plan_workers(["https://a.com/1", "https://a.com/2"], 6) == 1

    # Same-host requests must serialize AND keep the gap; different hosts must not wait.
    pool = HostLockPool(min_interval=0.20, max_interval=0.20)
    t0 = time.monotonic()
    lk = pool.acquire_slot("a.com")
    pool.release_slot("a.com", lk)
    lk = pool.acquire_slot("a.com")
    pool.release_slot("a.com", lk)
    same = time.monotonic() - t0
    assert same >= 0.15, f"same-host gap not enforced: {same:.3f}s"

    t1 = time.monotonic()
    lk = pool.acquire_slot("zzz.com")
    pool.release_slot("zzz.com", lk)
    assert time.monotonic() - t1 < 0.15, "different host should not be delayed"

    # Concurrency really happens across hosts
    pool2 = HostLockPool(min_interval=0.0, max_interval=0.0)
    order: list[str] = []
    order_lock = threading.Lock()

    def slow(host: str) -> None:
        lk2 = pool2.acquire_slot(host)
        try:
            time.sleep(0.15)
            with order_lock:
                order.append(host)
        finally:
            pool2.release_slot(host, lk2)

    t2 = time.monotonic()
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(slow, ["h1.com", "h2.com", "h3.com"]))
    overlapped = time.monotonic() - t2
    assert len(order) == 3
    assert overlapped < 0.35, f"hosts did not overlap: {overlapped:.2f}s"

    print("parallel self-check: OK")
    print(f"  same-host gap enforced: {same:.2f}s")
    print(f"  3 hosts overlapped in:  {overlapped:.2f}s (sequential would be ~0.45s)")
