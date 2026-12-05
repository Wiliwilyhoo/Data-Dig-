from __future__ import annotations

import json
import string
from pathlib import Path

import customtkinter as ctk
import openpyxl
import pytest

from collectors.live_boards import scrape_live_sources
from gui.app import App
from gui.i18n import DEFAULT_LANG, TRANSLATIONS, I18n
from parsers.html_parser import parse_job_html
from pipeline.processor import run_processing_pipeline
from storage.cache import RawCache, RawPageRecord
from utils.diagnostics import check_requirements, format_friendly_error

ROOT = Path(__file__).resolve().parent.parent
BANKS_CFG = ROOT / "config" / "banks.yaml"
KW_CFG = ROOT / "config" / "keywords.yaml"
REQS_PATH = ROOT / "requirements.txt"


def _placeholders(template: str) -> set[str]:
    formatter = string.Formatter()
    return {fname for _, fname, _, _ in formatter.parse(template) if fname is not None}


def test_i18n_vietnamese_default_and_key_parity() -> None:
    assert DEFAULT_LANG == "vi"
    i18n = I18n()
    assert i18n.lang == "vi"

    vi_keys = set(TRANSLATIONS["vi"].keys())
    en_keys = set(TRANSLATIONS["en"].keys())
    assert vi_keys == en_keys, f"Key mismatch: vi-en={vi_keys - en_keys}, en-vi={en_keys - vi_keys}"

    for k in vi_keys:
        assert _placeholders(TRANSLATIONS["vi"][k]) == _placeholders(
            TRANSLATIONS["en"][k]
        ), f"Placeholder mismatch on key '{k}'"


def test_diagnostics_requirements_and_friendly_errors() -> None:
    installed, missing = check_requirements(REQS_PATH)
    assert "pandas" in installed
    assert "openpyxl" in installed
    assert isinstance(missing, list)

    i18n_vi = I18n("vi")
    i18n_en = I18n("en")
    assert "Wi-Fi" in format_friendly_error("ConnectError: getaddrinfo failed", i18n_vi)
    assert "429" in format_friendly_error("HTTP 429 Too Many Requests", i18n_en)
    assert "SeleniumBase" in format_friendly_error("bot_or_captcha_challenge_detected", i18n_en)
    assert "Excel" in format_friendly_error("PermissionError: [Errno 13]", i18n_vi)
    assert "Timeout" in format_friendly_error("ReadTimeout: timed out", i18n_en)


def test_checkpoints_reset_clear_and_resume_skip(tmp_path: Path) -> None:
    db_path = tmp_path / "ckpt.sqlite"
    with RawCache(db_path) as cache:
        assert cache.is_task_done("live", "ubank:TCB") is False
        cache.mark_task_done("live", "ubank:TCB", items_found=10)
        assert cache.is_task_done("live", "ubank:TCB") is True
        summary = cache.get_checkpoint_summary("live")
        assert summary == {"done_tasks": 1, "total_items": 10}

        # Resume-from-checkpoint skips already-done task with zero network calls!
        res = scrape_live_sources(
            db_path=db_path,
            banks_config=BANKS_CFG,
            sources=["ubank"],
            bank_ids=["TCB"],
            resume_from_checkpoint=True,
        )
        assert res["completed_tasks"] == 1
        assert res["fetched_ok"] == 0
        assert res["failed"] == 0

        deleted = cache.reset_checkpoints(run_scope="live")
        assert deleted == 1
        assert cache.is_task_done("live", "ubank:TCB") is False

        cache.save_page(
            RawPageRecord(
                fetch_key="live:x",
                original_url="https://ub.com.vn/viec-lam/test-1",
                source="ubank",
                bank_hint="TCB",
                query_tag="q",
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=200,
                raw_html="<html><body>Hello</body></html>",
                fetched_at="2026-11-28T10:00:00+00:00",
            )
        )
        cache.clear_all_data()
        assert cache.get_stats()["total_pages"] == 0


def test_fast_jsonld_path_and_excel_export(tmp_path: Path) -> None:
    padding = "<div>padding</div>" * 500
    padded_html = f"""
    <!doctype html><html><head>
    <script type="application/ld+json">
    {{
      "@context": "https://schema.org/",
      "@type": "JobPosting",
      "title": "Senior Cloud Engineer (AWS / Kubernetes)",
      "datePosted": "2025-09-12",
      "hiringOrganization": {{"@type": "Organization", "name": "Techcombank"}},
      "jobLocation": {{"@type": "Place", "address": {{"@type": "PostalAddress", "addressLocality": "Hà Nội"}}}},
      "description": "<p>Mô tả công việc</p><p>Quản trị AWS và Kubernetes.</p><p>Yêu cầu ứng viên</p><p>Kinh nghiệm Terraform, Docker, Oracle DB.</p>"
    }}
    </script></head><body>{padding}</body></html>
    """
    parsed = parse_job_html(
        raw_html=padded_html,
        fetch_key="live:fast1",
        original_url="https://ub.com.vn/viec-lam/cloud-techcombank-999",
        source="ubank",
    )
    assert parsed.extraction_method == "jsonld"
    assert parsed.posted_date == "2025-09-12"
    assert parsed.company_name == "Techcombank"
    assert "AWS" in parsed.description_text
    assert "Terraform" in parsed.requirements_text

    db_path = tmp_path / "raw.sqlite"
    out_dir = tmp_path / "out"
    with RawCache(db_path) as cache:
        cache.save_page(
            RawPageRecord(
                fetch_key="live:fast1",
                original_url="https://ub.com.vn/viec-lam/cloud-techcombank-999",
                source="ubank",
                bank_hint="TCB",
                query_tag="ubank",
                wayback_timestamp=None,
                wayback_digest=None,
                status_code=200,
                raw_html=padded_html,
                fetched_at="2025-09-12T10:00:00+00:00",
            )
        )

    progress_events: list[dict[str, object]] = []
    summary = run_processing_pipeline(
        db_path=db_path,
        banks_config=BANKS_CFG,
        keywords_config=KW_CFG,
        output_dir=out_dir,
        export_excel=True,
        low_resource_mode=True,
        on_progress=lambda st: progress_events.append(st),
    )
    assert summary["stats"]["post_dedup_kept"] == 1
    xlsx_path = out_dir / "jobs_cleaned.xlsx"
    assert xlsx_path.exists()
    wb = openpyxl.load_workbook(xlsx_path)
    assert set(wb.sheetnames) == {"Cleaned_Jobs", "Coverage_Report"}
    wb.close()


@pytest.fixture(scope="module")
def gui_app(tmp_path_factory: pytest.TempPathFactory):
    ctk.set_appearance_mode("dark")
    prefs_path = tmp_path_factory.mktemp("gui") / "ui_settings.json"
    app = App(start_hidden=True, settings_path=prefs_path)
    yield app
    app.destroy()


def test_gui_resizable_low_resource_validation_and_prefs(gui_app: App) -> None:
    app = gui_app
    assert app.i18n.lang == "vi"
    assert len(app.banks_frame.get_selected_bank_ids()) == 15
    assert app.sources_frame.get_auto_process() is True
    assert app.sources_frame.get_resume_checkpoint() is True

    # Resizable left sidebar clamps cleanly
    app._set_sidebar_width(420)
    assert app._sidebar_width == 420
    app._set_sidebar_width(100)
    assert app._sidebar_width == 260
    app._set_sidebar_width(900)
    assert app._sidebar_width == 580

    # Low-resource mode turns on conservative delays & updates preview page size
    app.settings_frame.low_resource_var.set(True)
    app.settings_frame._handle_low_resource_toggle()
    assert app._low_resource_mode is True
    assert app.banks_frame._page_size == 20
    cfg = app.settings_frame.get_config()
    assert cfg["min_delay"] == 2.5
    assert cfg["use_browser"] is False

    # Validation catches invalid year order cleanly
    app.settings_frame.wb_from_var.set("2025")
    app.settings_frame.wb_to_var.set("2020")
    errs = app.settings_frame.validate_inputs(app.i18n)
    assert len(errs) >= 1
    app.settings_frame.wb_from_var.set("2019")
    app.settings_frame.wb_to_var.set("2026")
    assert app.settings_frame.validate_inputs(app.i18n) == []

    # Language toggle & preferences persistence round-trip
    app._on_language_change("en")
    assert app.i18n.lang == "en"
    assert app.scrape_frame.start_btn.cget("text") == TRANSLATIONS["en"]["btn_start"]
    assert app.settings_path.exists()
    saved = json.loads(app.settings_path.read_text(encoding="utf-8"))
    assert saved["lang"] == "en"
    assert saved["sidebar_width"] == 580
    assert saved["settings"]["low_resource_mode"] is True

    # Verify reload from persisted settings
    app._on_language_change("vi")
    app.settings_path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    app._load_preferences()
    assert app.i18n.lang == "en"
    assert app._sidebar_width == 580
    assert app._low_resource_mode is True

    # Reset back to Vietnamese default for subsequent tests
    app._on_language_change("vi")


def test_tooltips_and_browser_headless_coupling(gui_app: App) -> None:
    app = gui_app
    sf = app.settings_frame
    assert len(sf._tooltips) >= 12
    assert len(app.sources_frame._tooltips) >= 2

    # Headless checkbox starts disabled while SeleniumBase is unchecked
    assert sf.use_browser_var.get() is False
    assert sf.headless_cb.cget("state") == "disabled"

    # Enabling SeleniumBase enables Headless
    sf.use_browser_var.set(True)
    sf._sync_browser_controls()
    assert sf.headless_cb.cget("state") == "normal"
    sf.headless_var.set(True)

    # Disabling SeleniumBase resets and disables Headless
    sf.use_browser_var.set(False)
    sf._sync_browser_controls()
    assert sf.headless_var.get() is False
    assert sf.headless_cb.cget("state") == "disabled"

    # Tooltip switches dynamically between Vietnamese and English
    browser_tips = [t for t in sf._tooltips if t.widget is sf.use_browser_cb]
    assert len(browser_tips) == 1
    tip = browser_tips[0]
    app._on_language_change("vi")
    tip.show()
    assert tip._tip_label is not None
    assert "Chrome" in tip._tip_label.cget("text")
    assert "trình duyệt" in tip._tip_label.cget("text")
    tip.hide()
    assert tip._tip_win is None

    app._on_language_change("en")
    tip.show()
    assert tip._tip_label is not None
    assert "Uses a real Chrome browser" in tip._tip_label.cget("text")
    tip.hide()


def test_test_network_connection_checks_all_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    from collectors.fetcher import FetchResult, HttpFetcher
    from utils.diagnostics import NETWORK_TEST_TARGETS, test_network_connection

    called: list[tuple[str, str]] = []

    def fake_get(self, url, params=None, extra_headers=None):
        called.append(("GET", url))
        if "web.archive.org" in url:
            return FetchResult(
                url=url,
                status_code=429,
                text=None,
                error="HTTP 429",
                bytes_received=0,
                elapsed_sec=0.12,
            )
        return FetchResult(
            url=url,
            status_code=200,
            text="<html><body>ok</body></html>" * 40,
            error=None,
            bytes_received=1024,
            elapsed_sec=0.1,
        )

    def fake_post_json(self, url, payload, extra_headers=None):
        called.append(("POST_JSON", url))
        return FetchResult(
            url=url,
            status_code=200,
            text='{"data": []}',
            error=None,
            bytes_received=512,
            elapsed_sec=0.05,
        )

    monkeypatch.setattr(HttpFetcher, "get", fake_get)
    monkeypatch.setattr(HttpFetcher, "post_json", fake_post_json)

    streamed_items: list[dict[str, object]] = []
    progress_updates: list[dict[str, object]] = []
    res = test_network_connection(
        timeout=5.0,
        on_result=streamed_items.append,
        on_progress=progress_updates.append,
    )

    assert len(NETWORK_TEST_TARGETS) == 7
    assert len(called) == 7
    assert ("POST_JSON", "https://ms.vietnamworks.com/job-search/v1.0/search") in called
    called_urls = {url for _, url in called}
    for target in NETWORK_TEST_TARGETS:
        assert str(target["url"]) in called_urls

    assert len(streamed_items) == 7
    assert [it["source"] for it in streamed_items] == [t["source"] for t in NETWORK_TEST_TARGETS]
    wayback_item = next(it for it in streamed_items if it["source"] == "wayback")
    assert not wayback_item["ok"]
    assert wayback_item["status_code"] == 429

    assert res["ok"] is True
    assert res["ok_count"] == 6
    assert res["total_count"] == 7
    assert float(res["avg_kbps"]) > 0
    assert int(res["avg_latency_ms"]) > 0
    assert len(res["results"]) == 7
    assert progress_updates[-1]["completed_tasks"] == 7
    assert progress_updates[-1]["total_tasks"] == 7

    # Also verify all-fail aggregate response
    def fake_fail_get(self, url, params=None, extra_headers=None):
        return FetchResult(url=url, status_code=503, text=None, error="HTTP 503", bytes_received=0, elapsed_sec=0.2)

    def fake_fail_post(self, url, payload, extra_headers=None):
        return FetchResult(url=url, status_code=503, text=None, error="HTTP 503", bytes_received=0, elapsed_sec=0.2)

    monkeypatch.setattr(HttpFetcher, "get", fake_fail_get)
    monkeypatch.setattr(HttpFetcher, "post_json", fake_fail_post)
    res_fail = test_network_connection(timeout=3.0)
    assert res_fail["ok"] is False
    assert res_fail["ok_count"] == 0
    assert res_fail["total_count"] == 7
    assert res_fail["avg_kbps"] == 0.0
    assert res_fail["error"] == "HTTP 503"
