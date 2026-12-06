"""Tests for fintech extraction, press collection, anti-blocking escalation,
and the 2016-2026 date range widening."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from collectors.fetcher import FetchResult
from collectors.press import PUBLISHER_FEEDS, google_news_url, parse_rss
from collectors.resilient import KNOWN_HARD_HOSTS, HostPacer, classify_block
from parsers import parse_job_html
from parsers.date_parser import extract_posted_date, parse_rfc822_datetime
from pipeline import FintechExtractor, run_processing_pipeline
from storage import RawCache, RawPageRecord

ROOT = Path(__file__).resolve().parent.parent
BANKS_CFG = ROOT / "config" / "banks.yaml"
KW_CFG = ROOT / "config" / "keywords.yaml"
FINTECH_CFG = ROOT / "config" / "fintech_keywords.yaml"

JOB_2017_HTML = """
<html><head><script type="application/ld+json">
{"@type":"JobPosting","title":"Senior Core Banking Engineer (Temenos T24)",
 "datePosted":"2017-05-02","hiringOrganization":{"name":"Techcombank"},
 "description":"<p>Xay dung digital lending, tich hop eKYC va credit scoring. Core banking Temenos T24 tren AWS. Open API cho doi tac VNPay.</p>"}
</script></head><body></body></html>
"""

PRESS_HIRING_HTML = """
<html><head>
<meta name="press-published" content="Mon, 21 Nov 2016 08:00:00 GMT">
<meta name="press-publisher" content="CafeF"><title>t</title></head><body>
<h1>Techcombank tuyển dụng 1000 nhân sự công nghệ thông tin</h1>
<div class="press-summary">Ngân hàng đẩy mạnh chuyển đổi số, triển khai open banking.</div>
</body></html>
"""

PRESS_NOISE_HTML = """
<html><head>
<meta name="press-published" content="Tue, 05 Mar 2019 08:00:00 GMT">
<meta name="press-publisher" content="VnExpress"><title>t</title></head><body>
<h1>Techcombank khai mạc giải marathon quốc tế</h1>
<div class="press-summary">Giải chạy thu hút 10000 người tham gia.</div>
</body></html>
"""


def test_date_range_covers_2016_to_2026() -> None:
    """The old regex hardcoded 2019-2027 and silently dropped 2016-2018."""
    for year in range(2016, 2027):
        iso, parsed_year, src = extract_posted_date(None, f"Ngày đăng: 02/05/{year}")
        assert parsed_year == year, f"{year} not parsed: {iso} {src}"
        iso2, year2, _ = extract_posted_date(f"{year}-05-02", "")
        assert year2 == year, f"JSON-LD {year} not parsed"


def test_rfc822_rss_dates_take_priority() -> None:
    assert parse_rfc822_datetime("Mon, 21 Nov 2016 08:00:00 GMT").year == 2016
    # Two-digit year form emitted by several Vietnamese publishers
    assert parse_rfc822_datetime("Sat, 05 Dec 26 20:16:52 +0700").year == 2026
    assert parse_rfc822_datetime("not a date") is None
    assert parse_rfc822_datetime(None) is None

    iso, year, source = extract_posted_date(
        jsonld_date="2020-01-01", text="", rfc822_date="Mon, 21 Nov 2016 08:00:00 GMT"
    )
    assert (iso, year, source) == ("2016-11-21", 2016, "rss_pubdate")


def test_fintech_extraction_domains_and_vendors() -> None:
    ex = FintechExtractor(FINTECH_CFG)
    r = ex.extract(
        "Senior Engineer - Digital Lending Platform",
        "Triển khai loan origination, eKYC, credit scoring và open API.",
        "Kinh nghiệm NAPAS, VNPay, AML transaction monitoring.",
    )
    assert r.is_fintech_related
    for want in ("digital_lending", "ekyc_identity", "payments_wallets", "regtech_compliance"):
        assert want in r.domains, f"{want} missing from {r.domains}"
    assert "vnpay" in r.vendors
    # NAPAS is shared national infrastructure, not a vendor choice
    assert "napas" in r.domain_keywords["payments_wallets"]
    assert r.fintech_score > 0
    assert "digital lending" in r.all_keywords_str()


def test_fintech_word_boundaries_and_context_gate() -> None:
    ex = FintechExtractor(FINTECH_CFG)
    # 'sap' must not match inside 'sapphire'
    assert not ex.extract("Sapphire Lounge Host", "", "").is_fintech_related
    # Ambiguous names need finance/tech context
    dessert = ex.extract("Thợ làm bánh cake", "Trang trí bánh ngọt", "")
    assert "cake" not in dessert.vendors
    neobank = ex.extract("Product Owner", "Hợp tác Cake by VPBank cho ví điện tử", "")
    assert any("cake" in v for v in neobank.vendors)


def test_press_recruitment_marker_gate() -> None:
    ex = FintechExtractor(FINTECH_CFG)
    assert ex.has_recruitment_marker("Techcombank tuyển dụng 1000 nhân sự công nghệ")
    assert ex.has_recruitment_marker("VPBank mở rộng đội ngũ công nghệ")
    assert not ex.has_recruitment_marker("Techcombank khai mạc giải marathon")


def test_rss_parsing_and_google_news_year_windows() -> None:
    sample = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item><title>Bank tuyen dung IT</title><link>https://e.com/a</link>
      <pubDate>Mon, 21 Nov 2016 08:00:00 GMT</pubDate><source>CafeF</source>
      <description>&lt;p&gt;chuyen doi so&lt;/p&gt;</description></item>
      <item><title>no link</title><link></link></item>
    </channel></rss>"""
    items = parse_rss(sample)
    assert len(items) == 1
    assert items[0].publisher == "CafeF"
    assert "chuyen doi so" in items[0].summary
    assert parse_rss(b"") == [] and parse_rss(b"garbage") == []

    # after:/before: is what makes 2016-2018 reachable at all
    url = google_news_url('"Techcombank" tuyen dung', year=2017)
    assert "after%3A2017-01-01" in url and "before%3A2018-01-01" in url
    assert "after" not in google_news_url("x")
    assert len(PUBLISHER_FEEDS) >= 5


def test_block_classification_and_host_pacing() -> None:
    assert classify_block(FetchResult("u", 403, None, error="HTTP 403")) == "http_403"
    assert classify_block(FetchResult("u", 429, None, error="HTTP 429")) == "http_429"
    assert (
        classify_block(FetchResult("u", None, None, error="certificate is not valid"))
        == "tls_cert_invalid"
    )
    body = "<html>challenges.cloudflare.com</html>" + "x" * 900
    assert classify_block(FetchResult("u", 200, body)) == "bot_challenge_body"
    assert classify_block(FetchResult("u", 200, "tiny")) == "suspiciously_empty"
    assert classify_block(FetchResult("u", 200, "<html>" + "ok" * 900 + "</html>")) == ""

    # Hosts measured as blocking on 2026-12-05
    assert "www.topcv.vn" in KNOWN_HARD_HOSTS
    assert KNOWN_HARD_HOSTS["itviec.com"] == "tls_cert_invalid"

    pacer = HostPacer(min_interval_sec=0.20)
    import time

    t0 = time.monotonic()
    pacer.wait("a.com")
    pacer.wait("a.com")
    assert time.monotonic() - t0 >= 0.15
    t1 = time.monotonic()
    pacer.wait("other.com")
    assert time.monotonic() - t1 < 0.15


def test_press_record_parsed_as_separate_type() -> None:
    job = parse_job_html(JOB_2017_HTML, "k1", "https://e.com/1", "topcv", bank_hint="TCB")
    assert job.record_type == "job_posting"
    assert job.posted_year == 2017

    press = parse_job_html(
        PRESS_HIRING_HTML, "k2", "https://e.com/2", "press:gnews", bank_hint="TCB"
    )
    assert press.record_type == "press_mention"
    assert press.posted_year == 2016
    assert press.date_source == "rss_pubdate"
    assert press.publisher == "CafeF"


def test_end_to_end_splits_jobs_from_press(tmp_path: Path) -> None:
    db = tmp_path / "raw.sqlite"
    out = tmp_path / "out"
    rows = [
        (JOB_2017_HTML, "topcv", "TCB"),
        (PRESS_HIRING_HTML, "press:gnews", "TCB"),
        (PRESS_NOISE_HTML, "press:cafef", "TCB"),
    ]
    with RawCache(db) as cache:
        for i, (html_doc, source, hint) in enumerate(rows):
            cache.save_page(
                RawPageRecord(
                    fetch_key=f"k{i}",
                    original_url=f"https://e.com/{i}",
                    source=source,
                    bank_hint=hint,
                    query_tag="q",
                    wayback_timestamp=None,
                    wayback_digest=None,
                    status_code=200,
                    raw_html=html_doc,
                    fetched_at="2026-12-05T00:00:00+00:00",
                    error=None,
                )
            )

    summary = run_processing_pipeline(
        db_path=db,
        banks_config=BANKS_CFG,
        keywords_config=KW_CFG,
        fintech_config=FINTECH_CFG,
        output_dir=out,
        min_year=2016,
        max_year=2026,
    )
    stats = summary["stats"]

    # The job posting is counted as a job; the hiring article is a press signal;
    # the marathon article is discarded as neither.
    assert stats["post_dedup_kept"] == 1, stats
    assert stats["press_kept"] == 1, stats
    assert stats["press_skipped_no_recruitment_marker"] == 1, stats
    assert stats["fintech_related_kept"] >= 1, stats

    jobs = pd.read_csv(out / "jobs_cleaned.csv")
    assert list(jobs["record_type"].unique()) == ["job_posting"]
    assert jobs.iloc[0]["posted_year"] == 2017
    assert "fintech_keywords" in jobs.columns
    assert str(jobs.iloc[0]["fintech_domains"]).strip() != ""
    # A press article must never inflate the job count
    assert not (jobs["record_type"] == "press_mention").any()

    press = pd.read_csv(out / "press_signals.csv")
    assert len(press) == 1
    assert press.iloc[0]["record_type"] == "recruitment_notice"
    assert press.iloc[0]["posted_year"] == 2016

    fin = pd.read_csv(out / "fintech_keyword_report.csv")
    assert {"keyword", "bank_id", "posted_year", "mentions"} <= set(fin.columns)
    assert len(fin) > 0
    assert "fintech_report" in summary["outputs"]
    assert "press_csv" in summary["outputs"]

def test_press_bank_hint_fallback_is_low_confidence() -> None:
    """RSS titles are truncated and Google News hides the publisher URL, so a press
    record falls back to the collector's per-bank query attribution - but marked low."""
    from pipeline import BankNormalizer

    n = BankNormalizer(BANKS_CFG)
    m = n.resolve_by_id("TCB", reason="press_query_hint")
    assert m.bank_id == "TCB"
    assert m.confidence == "low"
    assert m.match_reason == "press_query_hint"
    assert n.resolve_by_id("NOPE").bank_id is None
    # A real posting on a career portal must still outrank this
    strong = n.resolve("Techcombank", "https://www.techcombankjobs.com/job/x/123", "Dev")
    assert strong.confidence == "high"

def test_fintech_report_includes_press_rows(tmp_path: Path) -> None:
    """A vendor named in a news article is evidence too, so the keyword report
    must cover press signals, tagged by record_type (regression: it only read jobs)."""
    db = tmp_path / "raw.sqlite"
    out = tmp_path / "out"
    with RawCache(db) as cache:
        cache.save_page(
            RawPageRecord(
                fetch_key="p0",
                original_url="https://e.com/p0",
                source="press:gnews",
                bank_hint="VPB",
                query_tag="q",
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=200,
                raw_html=(
                    '<html><head><meta name="press-published" '
                    'content="Mon, 21 Nov 2022 08:00:00 GMT">'
                    '<meta name="press-publisher" content="CafeF"><title>t</title>'
                    "</head><body><h1>VPBank tuyển dụng nhân sự công nghệ</h1>"
                    '<div class="press-summary">Ra mắt ngân hàng số Cake, '
                    "triển khai eKYC và open banking.</div></body></html>"
                ),
                fetched_at="2026-12-05T00:00:00+00:00",
                error=None,
            )
        )

    run_processing_pipeline(
        db_path=db,
        banks_config=BANKS_CFG,
        keywords_config=KW_CFG,
        fintech_config=FINTECH_CFG,
        output_dir=out,
        min_year=2016,
        max_year=2026,
    )
    fin = pd.read_csv(out / "fintech_keyword_report.csv")
    assert len(fin) > 0, "press fintech keywords missing from report"
    assert "record_type" in fin.columns
    assert (fin["record_type"] == "recruitment_notice").any()
    kws = set(fin["keyword"])
    assert "ekyc" in kws or "open banking" in kws, kws
    # 'cake' only counts because banking context is present in the same record
    assert "cake" in kws, kws

