from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml

from collectors.live_boards import BOARD_ADAPTERS, canonicalize_url, extract_matching_links
from parsers import parse_job_html
from pipeline import BankNormalizer, RoleClassifier, run_processing_pipeline
from storage import RawCache, RawPageRecord

ROOT = Path(__file__).resolve().parent.parent
BANKS_CFG = ROOT / "config" / "banks.yaml"
KW_CFG = ROOT / "config" / "keywords.yaml"


SAMPLE_JSONLD_HTML = """
<!doctype html>
<html>
<head>
  <title>Core Banking Engineer (Temenos T24) - Techcombank</title>
  <script type="application/ld+json">
  {
    "@context": "https://schema.org/",
    "@type": "JobPosting",
    "title": "Senior Core Banking Engineer (Temenos T24)",
    "datePosted": "2023-08-14",
    "hiringOrganization": {
      "@type": "Organization",
      "name": "Ngân hàng TMCP Kỹ Thương Việt Nam (Techcombank)"
    },
    "jobLocation": {
      "@type": "Place",
      "address": {
        "@type": "PostalAddress",
        "addressLocality": "Hà Nội",
        "addressCountry": "VN"
      }
    },
    "description": "<p>Vận hành và phát triển hệ thống Core Banking Temenos T24 trên nền tảng AWS và Kubernetes. Kinh nghiệm Oracle DB, Splunk SIEM.</p>"
  }
  </script>
</head>
<body></body>
</html>
"""

SAMPLE_CROSSPOST_HTML = """
<!doctype html>
<html>
<head><title>Senior Core Banking Engineer (Temenos T24)</title></head>
<body>
  <h1>Senior Core Banking Engineer (Temenos T24)</h1>
  <div class="company-name"><a href="#">Techcombank</a></div>
  <div class="job-description">
    Ngày đăng: 14/08/2023
    Mô tả công việc
    Vận hành và phát triển hệ thống Core Banking Temenos T24 trên nền tảng AWS và Kubernetes.
    Kinh nghiệm Oracle DB, Splunk SIEM.
    Yêu cầu ứng viên
    Tối thiểu 3 năm kinh nghiệm Temenos Transact hoặc T24, AWS, Oracle DB.
  </div>
</body>
</html>
"""

SAMPLE_NON_IT_HTML = """
<!doctype html>
<html>
<body>
  <h1>Giao dịch viên (Teller)</h1>
  <div class="company-name"><a href="#">Ngân hàng TMCP Á Châu</a></div>
  <div class="job-description">
    Ngày đăng: 10/03/2024
    Tiếp đón khách hàng tại quầy giao dịch, thực hiện thu chi tiền mặt.
  </div>
</body>
</html>
"""

SAMPLE_OUTSOURCE_HTML = """
<!doctype html>
<html>
<body>
  <h1>Java Backend Developer (Dự án Ngân hàng Techcombank)</h1>
  <div class="company-name"><a href="#">FPT Software</a></div>
  <div class="job-description">
    Ngày đăng: 11/05/2024
    Phát triển microservice Java Spring Boot, AWS cho khách hàng ngân hàng.
  </div>
</body>
</html>
"""

SAMPLE_SUBSIDIARY_HTML = """
<!doctype html>
<html>
<body>
  <h1>Data Engineer (AWS / Snowflake)</h1>
  <div class="company-name"><a href="#">FE Credit (VPBank)</a></div>
  <div class="job-description">
    Ngày đăng: 20/06/2022
    Xây dựng pipeline dữ liệu trên AWS và Snowflake.
  </div>
</body>
</html>
"""

SAMPLE_OPS_WAYBACK_HTML = """
<!doctype html>
<html>
<body>
  <h1>Chuyên viên Vận hành hệ thống Thanh toán (SWIFT / Way4)</h1>
  <div class="company-name"><a href="#">LienVietPostBank</a></div>
  <div class="job-description">
    Vận hành hệ thống thẻ Way4, cổng thanh toán SWIFT và cơ sở dữ liệu IBM DB2.
  </div>
</body>
</html>
"""


def test_parse_jsonld_and_dates() -> None:
    parsed = parse_job_html(
        raw_html=SAMPLE_JSONLD_HTML,
        fetch_key="live:tcb1",
        original_url="https://www.topcv.vn/viec-lam/core-banking/123.html",
        source="topcv",
        fetched_at="2026-11-18T10:00:00+00:00",
    )
    assert parsed.extraction_method == "jsonld"
    assert parsed.posted_date == "2023-08-14"
    assert parsed.posted_year == 2023
    assert parsed.date_source == "jsonld"
    assert "Techcombank" in parsed.company_name
    assert "Hà Nội" in parsed.location


def test_bank_normalizer_accuracy_and_exclusions() -> None:
    norm = BankNormalizer(BANKS_CFG)

    m1 = norm.resolve("Ngân hàng TMCP Kỹ Thương Việt Nam (Techcombank)", "https://topcv.vn/x")
    assert m1.bank_id == "TCB"
    assert m1.confidence == "high"

    m2 = norm.resolve("LienVietPostBank", "https://careerviet.vn/x")
    assert m2.bank_id == "LPB"

    m3 = norm.resolve("", "https://tuyendung.vietcombank.com.vn/job/1")
    assert m3.bank_id == "VCB"
    assert m3.match_reason.startswith("career_domain:")

    # Third-party outsourcer mentioning a bank must be excluded
    m4 = norm.resolve("FPT Software", "https://itviec.com/x", title="Java cho Techcombank")
    assert m4.bank_id is None
    assert m4.is_third_party_or_subsidiary is True

    # Consumer finance subsidiary excluded
    m5 = norm.resolve("FE Credit (VPBank)", "https://topcv.vn/y")
    assert m5.bank_id is None
    assert m5.is_third_party_or_subsidiary is True

    # Short alias 'MB' without bank context shouldn't falsely match random company
    m6 = norm.resolve("MB Logistics Co., Ltd", "https://topcv.vn/z")
    assert m6.bank_id is None

    # Short alias 'MB' WITH bank context matches MBB
    m7 = norm.resolve("Ngân hàng MB", "https://topcv.vn/z2")
    assert m7.bank_id == "MBB"


def test_role_classifier_and_tech_tagging() -> None:
    clf = RoleClassifier(KW_CFG)

    r_it = clf.classify(
        title="Senior Core Banking Engineer (Temenos T24)",
        description_text="Vận hành hệ thống Core Banking Temenos T24 trên AWS, Kubernetes, Oracle DB, Splunk.",
    )
    assert r_it.is_it_ops is True
    assert r_it.role_category == "IT_Tech"
    kw = r_it.detected_tech_keywords
    assert "core_banking" in kw and "temenos" in kw["core_banking"]
    assert "cloud" in kw and "aws" in kw["cloud"]
    assert "cybersecurity" in kw and "splunk" in kw["cybersecurity"]

    r_ops = clf.classify(
        title="Chuyên viên Vận hành hệ thống Thanh toán (SWIFT / Way4)",
        description_text="Vận hành hệ thống thẻ Way4 và IBM DB2.",
    )
    assert r_ops.is_it_ops is True
    assert r_ops.role_category == "IT_Ops"

    r_teller = clf.classify(
        title="Giao dịch viên (Teller)",
        description_text="Thực hiện thu chi tiền mặt tại quầy.",
    )
    assert r_teller.is_it_ops is False
    assert r_teller.role_category == "Non_IT"


def test_end_to_end_pipeline_dedup_and_export(tmp_path: Path) -> None:
    db_path = tmp_path / "raw_cache.sqlite"
    out_dir = tmp_path / "output"

    pages = [
        RawPageRecord(
            fetch_key="live:topcv:1",
            original_url="https://www.topcv.vn/viec-lam/t24/1.html",
            source="topcv",
            bank_hint=None,
            query_tag="tcb",
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=200,
            raw_html=SAMPLE_JSONLD_HTML,
            fetched_at="2026-11-18T10:00:00+00:00",
        ),
        RawPageRecord(
            fetch_key="live:careerviet:1",
            original_url="https://careerviet.vn/vi/tim-viec-lam/t24.1.html",
            source="careerviet",
            bank_hint=None,
            query_tag="tcb",
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=200,
            raw_html=SAMPLE_CROSSPOST_HTML,
            fetched_at="2026-11-18T10:01:00+00:00",
        ),
        RawPageRecord(
            fetch_key="live:topcv:nonit",
            original_url="https://www.topcv.vn/viec-lam/teller/2.html",
            source="topcv",
            bank_hint=None,
            query_tag="acb",
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=200,
            raw_html=SAMPLE_NON_IT_HTML,
            fetched_at="2026-11-18T10:02:00+00:00",
        ),
        RawPageRecord(
            fetch_key="live:fpt",
            original_url="https://itviec.com/it-jobs/java-fpt",
            source="itviec",
            bank_hint=None,
            query_tag="tcb",
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=200,
            raw_html=SAMPLE_OUTSOURCE_HTML,
            fetched_at="2026-11-18T10:03:00+00:00",
        ),
        RawPageRecord(
            fetch_key="live:fecredit",
            original_url="https://www.topcv.vn/viec-lam/fe/3.html",
            source="topcv",
            bank_hint=None,
            query_tag="vpb",
            wayback_timestamp=None,
            wayback_digest=None,
            status_code=200,
            raw_html=SAMPLE_SUBSIDIARY_HTML,
            fetched_at="2026-11-18T10:04:00+00:00",
        ),
        RawPageRecord(
            fetch_key="wayback:20200615090000:https://careerviet.vn/vi/tim-viec-lam/ops.html",
            original_url="https://careerviet.vn/vi/tim-viec-lam/ops.html",
            source="wayback:careerviet.vn",
            bank_hint=None,
            query_tag="careerviet.vn/*",
            wayback_timestamp="20200615090000",
            wayback_digest="DIGEST123",
            status_code=200,
            raw_html=SAMPLE_OPS_WAYBACK_HTML,
            fetched_at="2026-11-18T10:05:00+00:00",
        ),
    ]

    with RawCache(db_path) as cache:
        for p in pages:
            cache.save_page(p)

    summary = run_processing_pipeline(
        db_path=db_path,
        banks_config=BANKS_CFG,
        keywords_config=KW_CFG,
        output_dir=out_dir,
        min_year=2019,
        max_year=2026,
    )

    stats = summary["stats"]
    assert stats["raw_pages_read"] == 6
    assert stats["skipped_third_party_or_subsidiary"] == 2
    assert stats["skipped_non_it"] == 1
    assert stats["pre_dedup_kept"] == 3
    # TCB job posted on TopCV + CareerViet should collapse into 1 canonical job, leaving 2 total (TCB 2023 + LPB 2020)
    assert stats["post_dedup_kept"] == 2

    df = pd.read_parquet(out_dir / "jobs_cleaned.parquet")
    assert len(df) == 2
    tcb_row = df[df["bank_id"] == "TCB"].iloc[0]
    assert tcb_row["source_count"] == 2
    assert set(json.loads(tcb_row["source_urls_all"])) == {
        "https://www.topcv.vn/viec-lam/t24/1.html",
        "https://careerviet.vn/vi/tim-viec-lam/t24.1.html",
    }

    lpb_row = df[df["bank_id"] == "LPB"].iloc[0]
    assert lpb_row["posted_year"] == 2020
    assert lpb_row["date_source"] == "wayback_capture"

    cov = pd.read_csv(out_dir / "coverage_report.csv")
    assert set(cov["bank_id"]) == {"TCB", "LPB"}


SAMPLE_VNW_API_JSON = json.dumps(
    {
        "jobId": 2133778,
        "jobTitle": "Data Science Expert",
        "companyName": "Techcombank",
        "approvedOn": "2026-11-20T15:35:59+07:00",
        "createdOn": "2026-11-20T15:35:22+07:00",
        "jobUrl": "https://www.vietnamworks.com/data-science-expert-2133778-jv",
        "workingLocations": [{"cityNameVI": "Hà Nội"}],
        "skills": [{"skillName": "Python"}, {"skillName": "AWS"}, {"skillName": "PyTorch"}],
        "jobDescription": "<p>Build forecasting and GenAI models on AWS.</p>",
        "jobRequirement": "<p>5+ years Data Science, Oracle DB, Spark, LLM.</p>",
    },
    ensure_ascii=False,
)


def test_vietnamworks_api_json_parsing_and_pipeline(tmp_path: Path) -> None:
    parsed = parse_job_html(
        raw_html=SAMPLE_VNW_API_JSON,
        fetch_key="live:https://www.vietnamworks.com/data-science-expert-2133778-jv",
        original_url="https://www.vietnamworks.com/data-science-expert-2133778-jv",
        source="vietnamworks",
        fetched_at="2026-11-28T10:00:00+00:00",
        bank_hint="TCB",
    )
    assert parsed.extraction_method == "vietnamworks_api"
    assert parsed.posted_date == "2026-11-20"
    assert parsed.posted_year == 2026
    assert parsed.date_source == "api_json"
    assert parsed.title == "Data Science Expert"
    assert parsed.location == "Hà Nội"
    assert "PyTorch" in parsed.requirements_text

    db_path = tmp_path / "vnw.sqlite"
    out_dir = tmp_path / "out"
    with RawCache(db_path) as cache:
        cache.save_page(
            RawPageRecord(
                fetch_key="live:https://www.vietnamworks.com/data-science-expert-2133778-jv",
                original_url="https://www.vietnamworks.com/data-science-expert-2133778-jv",
                source="vietnamworks",
                bank_hint="TCB",
                query_tag="vnw_api:Techcombank",
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=200,
                raw_html=SAMPLE_VNW_API_JSON,
                fetched_at="2026-11-28T10:00:00+00:00",
            )
        )

    summary = run_processing_pipeline(
        db_path=db_path,
        banks_config=BANKS_CFG,
        keywords_config=KW_CFG,
        output_dir=out_dir,
    )
    assert summary["stats"]["post_dedup_kept"] == 1
    df = pd.read_parquet(out_dir / "jobs_cleaned.parquet")
    row = df.iloc[0]
    assert row["bank_id"] == "TCB"
    assert row["date_source"] == "api_json"
    assert row["extraction_method"] == "vietnamworks_api"
    assert "ai_platform" in row["detected_tech_domains"]


def test_live_board_link_filters_and_url_canonicalization() -> None:
    ub_html = """
    <html><body>
      <a href="/viec-lam/expert-product-techcombank-61900944">Real Job</a>
      <a href="/viec-lam/so-sanh?tin=expert-product-techcombank-61900944">Compare Link</a>
      <a href="/tai-khoan/viec-lam/trao-doi">Account Link</a>
    </body></html>
    """
    ub_links = extract_matching_links(
        ub_html,
        "https://ub.com.vn/viec-lam",
        BOARD_ADAPTERS["ubank"].job_link_regex,
        strip_query=True,
    )
    assert ub_links == ["https://ub.com.vn/viec-lam/expert-product-techcombank-61900944"]

    topcv_html = """
    <html><body>
      <a href="https://www.topcv.vn/viec-lam/data-scientist/2363245.html?ta_source=JobSearchList&u_sr_id=abc">Job 1</a>
      <a href="https://www.topcv.vn/viec-lam/data-scientist/2363245.html?ta_source=Other&u_sr_id=xyz">Job 1 Dup</a>
    </body></html>
    """
    topcv_links = extract_matching_links(
        topcv_html,
        "https://www.topcv.vn/tim-viec-lam-techcombank",
        BOARD_ADAPTERS["topcv"].job_link_regex,
        strip_query=True,
    )
    assert topcv_links == ["https://www.topcv.vn/viec-lam/data-scientist/2363245.html"]

    itviec_html = """
    <html><body>
      <a href="https://itviec.com/it-jobs/java?click_source=Navigation">Skill Tag</a>
      <a href="https://itviec.com/it-jobs/quality-engineering-techcombank-1151?lab_feature=1">Real IT Job</a>
    </body></html>
    """
    it_links = extract_matching_links(
        itviec_html,
        "https://itviec.com/companies/techcombank",
        BOARD_ADAPTERS["itviec"].job_link_regex,
        strip_query=True,
    )
    assert it_links == ["https://itviec.com/it-jobs/quality-engineering-techcombank-1151"]
    assert (
        canonicalize_url("https://www.topcv.vn/viec-lam/a/1.html?x=1#frag", strip_query=True)
        == "https://www.topcv.vn/viec-lam/a/1.html"
    )


def test_banks_yaml_registry_and_portal_subsidiary_exclusion() -> None:
    with open(BANKS_CFG, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    banks = cfg["banks"]
    assert len(banks) == 27, "registry should cover all 27 Vietnamese commercial banks"
    for b in banks:
        assert b.get("ubank_slug"), f"Missing ubank_slug on {b['id']}"
        for dom in b.get("career_domains", []):
            assert "://" not in dom and " " not in dom

    norm = BankNormalizer(BANKS_CFG)
    # www.techcombankjobs.com resolves to TCB
    m_tcb = norm.resolve("", "https://www.techcombankjobs.com/job/Senior-Cloud/123/")
    assert m_tcb.bank_id == "TCB"
    # Techcom Insurance posting hosted on TCB portal is excluded as subsidiary
    m_ins = norm.resolve(
        "",
        "https://www.techcombankjobs.com/job/TP_-Ha-Noi-Expert%2C-AI-Engineer-%28Techcom-Insurance%29/61107844/",
        title="Expert, AI Engineer (Techcom Insurance)",
    )
    assert m_ins.bank_id is None
    assert m_ins.is_third_party_or_subsidiary is True
