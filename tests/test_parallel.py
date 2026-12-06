"""Tests for host-parallel fetching.

The contract under test: concurrency ACROSS hosts, strict serialization WITHIN a
host. If that second half ever breaks, the scraper starts hammering individual
sites, which is exactly what gets an IP blocked.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from collectors.parallel import (
    DEFAULT_MAX_WORKERS,
    SERIAL_ONLY_HOSTS,
    HostLockPool,
    group_by_host,
    host_of,
    plan_workers,
)


def test_host_extraction_and_grouping() -> None:
    assert host_of("https://A.COM/path?q=1") == "a.com"
    assert host_of("https://ub.com.vn/viec-lam") == "ub.com.vn"
    assert host_of("not a url") == ""

    groups = group_by_host(
        ["https://a.com/1", "https://a.com/2", "https://b.com/1"]
    )
    assert groups["a.com"] == ["https://a.com/1", "https://a.com/2"]
    assert len(groups) == 2


def test_worker_count_never_exceeds_usable_hosts() -> None:
    # More workers than hosts cannot help (per-host work is serialized) and would
    # only pile onto one site, so the planner clamps.
    assert plan_workers(["https://a.com/1", "https://a.com/2"], max_workers=6) == 1
    assert plan_workers(
        ["https://a.com/1", "https://b.com/1", "https://c.com/1"], max_workers=6
    ) == 3
    assert plan_workers([f"https://h{i}.com/" for i in range(20)], max_workers=6) == 6
    assert plan_workers([], max_workers=6) == 1


def test_rate_limited_hosts_are_excluded_from_parallelism() -> None:
    """Wayback and Google News 429 hard on concurrent access; topcv already blocks."""
    assert "web.archive.org" in SERIAL_ONLY_HOSTS
    assert "news.google.com" in SERIAL_ONLY_HOSTS
    assert plan_workers(["https://web.archive.org/a"], max_workers=6) == 1
    # Archive URLs must not inflate the worker count
    mixed = ["https://web.archive.org/a", "https://news.google.com/b", "https://a.com/c"]
    assert plan_workers(mixed, max_workers=6) == 1


def test_same_host_requests_stay_serialized_with_full_delay() -> None:
    """The load a single site sees must be identical to the sequential scraper."""
    pool = HostLockPool(min_interval=0.20, max_interval=0.20)
    t0 = time.monotonic()
    for _ in range(3):
        lock = pool.acquire_slot("a.com")
        pool.release_slot("a.com", lock)
    elapsed = time.monotonic() - t0
    # 3 sequential slots == 2 enforced gaps
    assert elapsed >= 0.30, f"per-host delay not enforced: {elapsed:.3f}s"


def test_different_hosts_do_not_block_each_other() -> None:
    pool = HostLockPool(min_interval=0.30, max_interval=0.30)
    lock = pool.acquire_slot("a.com")
    pool.release_slot("a.com", lock)

    t0 = time.monotonic()
    lock2 = pool.acquire_slot("b.com")
    pool.release_slot("b.com", lock2)
    assert time.monotonic() - t0 < 0.20, "a different host should not wait"


def test_hosts_actually_overlap_under_threads() -> None:
    pool = HostLockPool(min_interval=0.0, max_interval=0.0)
    done: list[str] = []
    guard = threading.Lock()

    def work(host: str) -> None:
        lock = pool.acquire_slot(host)
        try:
            time.sleep(0.15)
            with guard:
                done.append(host)
        finally:
            pool.release_slot(host, lock)

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(work, ["h1.com", "h2.com", "h3.com", "h4.com"]))
    elapsed = time.monotonic() - t0

    assert len(done) == 4
    # Sequential would be ~0.60s; overlapped should be far less.
    assert elapsed < 0.40, f"hosts did not overlap: {elapsed:.2f}s"


def test_same_host_is_serialized_even_under_many_threads() -> None:
    """Four threads, one host: entries must never overlap."""
    pool = HostLockPool(min_interval=0.0, max_interval=0.0)
    concurrent = 0
    max_concurrent = 0
    guard = threading.Lock()

    def work(_i: int) -> None:
        nonlocal concurrent, max_concurrent
        lock = pool.acquire_slot("same.com")
        try:
            with guard:
                concurrent += 1
                max_concurrent = max(max_concurrent, concurrent)
            time.sleep(0.05)
            with guard:
                concurrent -= 1
        finally:
            pool.release_slot("same.com", lock)

    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(work, range(6)))

    assert max_concurrent == 1, f"same host ran {max_concurrent} requests at once"


def test_default_worker_count_is_conservative() -> None:
    assert 1 < DEFAULT_MAX_WORKERS <= 8
