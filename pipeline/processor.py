from __future__ import annotations

import gc
import json
import time
from pathlib import Path
from typing import Callable, Optional

import pandas as pd

from parsers.html_parser import parse_job_html
from storage.cache import RawCache

from .classify_role import RoleClassifier
from .extract_fintech import FintechExtractor
from .dedup import JobCandidate, candidates_to_records, deduplicate_jobs
from .normalize_bank import BankNormalizer


def _build_candidate(
    parsed,
    bank_match,
    role_cls,
    fx,
    wayback_timestamp: Optional[str],
    record_type: str,
) -> JobCandidate:
    """Assemble a JobCandidate from parsed text + bank/role/fintech signals."""
    return JobCandidate(
        fetch_key=parsed.fetch_key,
        original_url=parsed.original_url,
        source=parsed.source,
        bank_id=bank_match.bank_id,
        bank_name=bank_match.bank_name or bank_match.bank_id,
        ticker=bank_match.ticker,
        bank_confidence=bank_match.confidence,
        bank_match_reason=bank_match.match_reason,
        title=parsed.title,
        company_name=parsed.company_name,
        posted_date=parsed.posted_date,
        posted_year=parsed.posted_year,
        date_source=parsed.date_source,
        location=parsed.location,
        description_text=parsed.description_text,
        requirements_text=parsed.requirements_text,
        full_text=parsed.full_text,
        extraction_method=parsed.extraction_method,
        is_it_ops=role_cls.is_it_ops,
        role_category=role_cls.role_category,
        matched_role_terms=role_cls.matched_role_terms,
        detected_tech_domains=role_cls.tech_domains_str(),
        detected_tech_keywords=role_cls.tech_keywords_json(),
        wayback_timestamp=wayback_timestamp,
        record_type=record_type,
        publisher=getattr(parsed, "publisher", ""),
        fintech_domains=fx.domains_str(),
        fintech_keywords=fx.all_keywords_str(),
        fintech_vendors=fx.vendors_str(),
        fintech_vendors_json=fx.vendors_json(),
        fintech_keywords_json=fx.keywords_json(),
        is_fintech_related=fx.is_fintech_related,
        fintech_score=fx.fintech_score,
    )


def _build_fintech_report(df: pd.DataFrame) -> pd.DataFrame:
    """Long-format keyword x bank x year counts, for vendor-concentration analysis."""
    cols = ("fintech_keywords", "bank_id", "posted_year")
    if df.empty or not all(c in df.columns for c in cols):
        return pd.DataFrame(columns=["keyword", "bank_id", "posted_year", "mentions"])

    rows: list[dict[str, object]] = []
    for _, r in df.iterrows():
        kws = str(r.get("fintech_keywords") or "").strip()
        if not kws or kws.lower() == "nan":
            continue
        year = r.get("posted_year")
        for kw in dict.fromkeys(k for k in kws.split(";") if k):
            rows.append(
                {
                    "keyword": kw,
                    "bank_id": r.get("bank_id"),
                    "posted_year": "unknown" if pd.isna(year) else year,
                    "record_type": r.get("record_type") or "job_posting",
                }
            )
    out_cols = ["keyword", "bank_id", "posted_year", "record_type", "mentions"]
    if not rows:
        return pd.DataFrame(columns=out_cols)

    long_df = pd.DataFrame(rows)
    agg = (
        long_df.groupby(["keyword", "bank_id", "posted_year", "record_type"], dropna=False)
        .size()
        .reset_index(name="mentions")
    )
    return agg.sort_values(["mentions", "keyword"], ascending=[False, True]).reset_index(drop=True)


def _export_excel_workbook(
    df: pd.DataFrame,
    cov_df: pd.DataFrame,
    xlsx_path: Path,
    sheet_names: tuple[str, str] = ("Cleaned_Jobs", "Coverage_Report"),
) -> bool:
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        return False

    try:
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name=sheet_names[0], index=False)
            cov_df.to_excel(writer, sheet_name=sheet_names[1], index=False)
            for sheet_name in sheet_names:
                ws = writer.sheets[sheet_name]
                ws.freeze_panes = "A2"
                for col_cells in ws.columns:
                    col_letter = col_cells[0].column_letter
                    max_len = 12
                    for cell in col_cells[:150]:
                        val_len = len(str(cell.value or ""))
                        if val_len > max_len:
                            max_len = val_len
                    ws.column_dimensions[col_letter].width = min(55, max_len + 3)
        return True
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot write {xlsx_path} — close it in Excel and try again."
        ) from exc


def run_processing_pipeline(
    db_path: Path | str,
    banks_config: Path | str,
    keywords_config: Path | str,
    output_dir: Path | str,
    fintech_config: Optional[Path | str] = None,
    min_year: int = 2019,
    max_year: int = 2026,
    keep_non_it: bool = False,
    body_jaccard_threshold: float = 0.80,
    title_plus_body_threshold: float = 0.65,
    on_log: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[dict[str, object]], None]] = None,
    low_resource_mode: bool = False,
    export_excel: bool = True,
) -> dict[str, object]:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    if on_log:
        on_log(
            f"Processing raw cache ({min_year}-{max_year}, keep_non_it={keep_non_it}, "
            f"jaccard={body_jaccard_threshold:.2f}, title+body={title_plus_body_threshold:.2f})...",
            "info",
        )

    normalizer = BankNormalizer(banks_config)
    classifier = RoleClassifier(keywords_config)
    fintech_cfg = Path(fintech_config) if fintech_config else (
        Path(banks_config).parent / "fintech_keywords.yaml"
    )
    fintech = FintechExtractor(fintech_cfg)

    stats: dict[str, int] = {
        "raw_pages_read": 0,
        "skipped_unmatched_bank": 0,
        "skipped_third_party_or_subsidiary": 0,
        "skipped_out_of_year_range": 0,
        "skipped_non_it": 0,
        "pre_dedup_kept": 0,
        "post_dedup_kept": 0,
        "press_articles_read": 0,
        "press_kept": 0,
        "press_skipped_no_recruitment_marker": 0,
        "fintech_related_kept": 0,
    }

    press_candidates: list[JobCandidate] = []

    candidates: list[JobCandidate] = []
    start_ts = time.monotonic()

    def _maybe_report_progress() -> None:
        if on_progress is None or stats["raw_pages_read"] % 10 != 0:
            return
        elapsed = max(0.2, time.monotonic() - start_ts)
        on_progress(
            {
                "completed_tasks": stats["raw_pages_read"],
                "total_tasks": max(total_raw, stats["raw_pages_read"]),
                "fetched_ok": stats["pre_dedup_kept"] + stats["press_kept"],
                "skipped_cached": 0,
                "failed": 0,
                "net_kbps": 0.0,
                "pages_per_min": round((stats["raw_pages_read"] / elapsed) * 60.0, 1),
                "current_action": f"Parsing {stats['raw_pages_read']}/{total_raw}",
                "last_error": "",
            }
        )

    with RawCache(db_path) as cache:
        total_raw = int(cache.get_stats().get("ok_pages") or 0)
        for raw in cache.iter_raw_pages(only_ok=True):
            stats["raw_pages_read"] += 1
            parsed = parse_job_html(
                raw_html=raw.raw_html or "",
                fetch_key=raw.fetch_key,
                original_url=raw.original_url,
                source=raw.source,
                wayback_timestamp=raw.wayback_timestamp,
                fetched_at=raw.fetched_at,
                bank_hint=raw.bank_hint,
            )

            fx = fintech.extract(
                title=parsed.title,
                description_text=parsed.description_text,
                requirements_text=parsed.requirements_text,
            )

            # ── Press records take a separate route ──────────────────────────
            # A news article is evidence about hiring, not a job posting, so it
            # must never be counted as one. It goes to press_signals.* instead.
            if parsed.record_type == "press_mention":
                stats["press_articles_read"] += 1
                press_bank = normalizer.resolve(
                    company_name="",
                    original_url=parsed.original_url,
                    title=parsed.title,
                    full_text=parsed.full_text,
                    bank_hint=parsed.bank_hint,
                )
                # A press record is reached through a per-bank query, so bank_hint is
                # the collector's own attribution. RSS gives only a truncated title
                # (and Google News hides the publisher URL behind a redirect), so
                # requiring the bank name *inside* that snippet would discard most
                # real articles. We therefore trust the hint but mark it low
                # confidence, and the recruitment/fintech gate below still applies.
                if not press_bank.bank_id and parsed.bank_hint:
                    press_bank = normalizer.resolve_by_id(
                        parsed.bank_hint, reason="press_query_hint"
                    )
                if not press_bank.bank_id:
                    stats["skipped_unmatched_bank"] += 1
                elif parsed.posted_year is not None and not (
                    min_year <= parsed.posted_year <= max_year
                ):
                    stats["skipped_out_of_year_range"] += 1
                else:
                    has_marker = fintech.has_recruitment_marker(parsed.full_text)
                    if not has_marker and not fx.is_fintech_related:
                        stats["press_skipped_no_recruitment_marker"] += 1
                    else:
                        stats["press_kept"] += 1
                        press_candidates.append(
                            _build_candidate(
                                parsed=parsed,
                                bank_match=press_bank,
                                role_cls=classifier.classify(
                                    title=parsed.title,
                                    description_text=parsed.description_text,
                                    requirements_text=parsed.requirements_text,
                                ),
                                fx=fx,
                                wayback_timestamp=raw.wayback_timestamp,
                                record_type=(
                                    "recruitment_notice" if has_marker else "press_mention"
                                ),
                            )
                        )
                _maybe_report_progress()
                continue

            bank_match = normalizer.resolve(
                company_name=parsed.company_name,
                original_url=parsed.original_url,
                title=parsed.title,
                full_text=parsed.full_text,
                bank_hint=parsed.bank_hint,
            )

            if bank_match.is_third_party_or_subsidiary:
                stats["skipped_third_party_or_subsidiary"] += 1
            elif not bank_match.bank_id:
                stats["skipped_unmatched_bank"] += 1
            elif parsed.posted_year is not None and not (min_year <= parsed.posted_year <= max_year):
                stats["skipped_out_of_year_range"] += 1
            else:
                role_cls = classifier.classify(
                    title=parsed.title,
                    description_text=parsed.description_text,
                    requirements_text=parsed.requirements_text,
                )
                if not keep_non_it and not role_cls.is_it_ops:
                    stats["skipped_non_it"] += 1
                else:
                    stats["pre_dedup_kept"] += 1
                    if fx.is_fintech_related:
                        stats["fintech_related_kept"] += 1
                    candidates.append(
                        _build_candidate(
                            parsed=parsed,
                            bank_match=bank_match,
                            role_cls=role_cls,
                            fx=fx,
                            wayback_timestamp=raw.wayback_timestamp,
                            record_type="job_posting",
                        )
                    )

            _maybe_report_progress()

            if stats["raw_pages_read"] % 50 == 0:
                gc.collect()
            if low_resource_mode and stats["raw_pages_read"] % 25 == 0:
                time.sleep(0.02)

    deduped = deduplicate_jobs(
        candidates,
        body_jaccard_threshold=body_jaccard_threshold,
        title_plus_body_threshold=title_plus_body_threshold,
    )
    stats["post_dedup_kept"] = len(deduped)

    # Press articles are deduplicated separately so a news story can never merge
    # with, or displace, an actual job posting.
    deduped_press = deduplicate_jobs(
        press_candidates,
        body_jaccard_threshold=body_jaccard_threshold,
        title_plus_body_threshold=title_plus_body_threshold,
    )
    stats["press_post_dedup_kept"] = len(deduped_press)

    records = candidates_to_records(deduped)
    df = pd.DataFrame(records)

    csv_path = out_path / "jobs_cleaned.csv"
    parquet_path = out_path / "jobs_cleaned.parquet"
    coverage_path = out_path / "coverage_report.csv"
    xlsx_path = out_path / "jobs_cleaned.xlsx"
    summary_path = out_path / "processing_summary.json"

    if df.empty:
        df = pd.DataFrame(
            columns=[
                "job_id",
                "bank_id",
                "bank_name",
                "ticker",
                "bank_confidence",
                "bank_match_reason",
                "posted_year",
                "posted_date",
                "date_source",
                "title",
                "company_name_raw",
                "location",
                "role_category",
                "is_it_ops",
                "matched_role_terms",
                "detected_tech_domains",
                "detected_tech_keywords",
                "description_text",
                "requirements_text",
                "full_text",
                "primary_source",
                "primary_url",
                "source_count",
                "sources_all",
                "source_urls_all",
                "extraction_method",
                "record_type",
                "fintech_domains",
                "fintech_keywords",
                "fintech_vendors",
                "is_fintech_related",
                "fintech_score",
                "publisher",
            ]
        )
        cov_df = pd.DataFrame(columns=["bank_id", "total"])
    else:
        cov_df = pd.pivot_table(
            df.assign(year_col=df["posted_year"].fillna("unknown").astype(str)),
            index="bank_id",
            columns="year_col",
            values="job_id",
            aggfunc="count",
            fill_value=0,
        )
        cov_df["total"] = cov_df.sum(axis=1)
        cov_df = cov_df.sort_values("total", ascending=False).reset_index()

    try:
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        df.to_parquet(parquet_path, index=False)
        cov_df.to_csv(coverage_path, index=False, encoding="utf-8-sig")
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot write output files in {out_path} — close any open CSV/Excel files and retry."
        ) from exc

    outputs: dict[str, str] = {
        "csv": str(csv_path),
        "parquet": str(parquet_path),
        "coverage_report": str(coverage_path),
    }

    # ── Press signals: separate files, separate unit of count ────────────────
    press_records = candidates_to_records(deduped_press)
    press_df = pd.DataFrame(press_records)
    if not press_df.empty:
        press_csv = out_path / "press_signals.csv"
        press_xlsx = out_path / "press_signals.xlsx"
        keep_cols = [
            c
            for c in (
                "job_id", "record_type", "bank_id", "bank_name", "posted_year",
                "posted_date", "date_source", "title", "publisher", "primary_url",
                "fintech_domains", "fintech_keywords", "fintech_vendors",
                "is_fintech_related", "fintech_score", "detected_tech_domains",
                "role_category", "primary_source", "source_count",
            )
            if c in press_df.columns
        ]
        press_out = press_df[keep_cols]
        try:
            press_out.to_csv(press_csv, index=False, encoding="utf-8-sig")
            outputs["press_csv"] = str(press_csv)
            if export_excel:
                press_fin = _build_fintech_report(press_df)
                if _export_excel_workbook(
                    press_out, press_fin, press_xlsx,
                    sheet_names=("Press_Signals", "Fintech_Keywords"),
                ):
                    outputs["press_excel"] = str(press_xlsx)
        except PermissionError:
            pass

    if export_excel and _export_excel_workbook(df, cov_df, xlsx_path):
        outputs["excel"] = str(xlsx_path)

    # ── Fintech keyword frequency, for vendor-concentration analysis ─────────
    # Built from postings AND press signals: a fintech vendor named in a news
    # article is just as much evidence of a partnership as one named in a job ad,
    # and `record_type` keeps the two distinguishable downstream.
    fintech_path = out_path / "fintech_keyword_report.csv"
    combined = [d for d in (df, press_df) if not d.empty]
    fin_source = pd.concat(combined, ignore_index=True) if combined else df
    fin_df = _build_fintech_report(fin_source)
    try:
        fin_df.to_csv(fintech_path, index=False, encoding="utf-8-sig")
        outputs["fintech_report"] = str(fintech_path)
    except PermissionError:
        pass

    summary = {
        "stats": stats,
        "outputs": outputs,
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    if on_log:
        on_log(
            f"Processing complete: {stats['raw_pages_read']} raw -> "
            f"{stats['post_dedup_kept']} cleaned jobs "
            f"({stats['fintech_related_kept']} fintech-related), "
            f"{stats.get('press_post_dedup_kept', 0)} press signals.",
            "success",
        )
    return summary
