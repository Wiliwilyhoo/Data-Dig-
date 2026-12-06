"""The archive queue is dominated by career *homepages* captured hundreds of times.
A plain timestamp sweep therefore spends almost its whole budget re-downloading one
page, which is why the prioritized queue exists. These tests lock that in.
"""

from __future__ import annotations

from pathlib import Path

from storage import RawCache
from storage.cache import CdxRecord


def _seed(cache: RawCache) -> None:
    rows = [
        # Same homepage captured many times -> must collapse to one row
        ("k1", "http://tuyendung.x.vn/", "tuyendung.x.vn", "20160101000000"),
        ("k2", "http://tuyendung.x.vn/", "tuyendung.x.vn", "20170101000000"),
        ("k3", "http://tuyendung.x.vn/", "tuyendung.x.vn", "20180101000000"),
        # Real job-detail pages
        ("k4", "http://tuyendung.x.vn/jobdetail/100", "tuyendung.x.vn", "20160202000000"),
        ("k5", "http://tuyendung.x.vn/jobdetail/100", "tuyendung.x.vn", "20190202000000"),
        ("k6", "http://tuyendung.x.vn/viec-lam/dev-1", "tuyendung.x.vn", "20170303000000"),
        # Static assets must never be fetched
        ("k7", "http://tuyendung.x.vn/img/job-banner.png", "tuyendung.x.vn", "20170404000000"),
        ("k8", "http://tuyendung.x.vn/js/jobs.js", "tuyendung.x.vn", "20170404000000"),
    ]
    cache.add_cdx_records(
        CdxRecord(
            original_url=url,
            timestamp=ts,
            digest=key + "digest",
            mimetype="text/html",
            statuscode="200",
            domain=dom,
            query_tag="t",
        )
        for key, url, dom, ts in rows
    )


def test_job_paths_only_drops_assets_and_keeps_postings(tmp_path: Path) -> None:
    with RawCache(tmp_path / "c.sqlite") as cache:
        _seed(cache)
        urls = [r["original_url"] for r in cache.iter_pending_cdx(job_paths_only=True)]
    assert not any(u.endswith((".png", ".js")) for u in urls), urls
    assert any("jobdetail/100" in u for u in urls)
    assert any("viec-lam/dev-1" in u for u in urls)


def test_distinct_urls_collapses_repeated_captures(tmp_path: Path) -> None:
    """This collapse is the whole speed win: one row per URL, not per capture."""
    with RawCache(tmp_path / "c.sqlite") as cache:
        _seed(cache)
        rows = list(cache.iter_pending_cdx(job_paths_only=True, distinct_urls=True))
        urls = [r["original_url"] for r in rows]

    assert len(urls) == len(set(urls)), f"duplicate URLs survived: {urls}"
    # jobdetail/100 was captured in 2016 and 2019; the earliest is the one kept,
    # since a later capture is more likely to show an expired posting.
    detail = [r for r in rows if "jobdetail/100" in r["original_url"]]
    assert len(detail) == 1
    assert detail[0]["timestamp"] == "20160202000000"


def test_unfiltered_queue_is_still_the_default(tmp_path: Path) -> None:
    """Prioritization must be opt-in so no existing caller silently loses rows."""
    with RawCache(tmp_path / "c.sqlite") as cache:
        _seed(cache)
        assert len(list(cache.iter_pending_cdx())) == 8
