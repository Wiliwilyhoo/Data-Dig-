from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

NON_ALNUM_RE = re.compile(r"[^\w\s]", re.UNICODE)
SPACE_RE = re.compile(r"\s+")

DATE_SOURCE_PRIORITY = {
    "jsonld": 6,
    "api_json": 6,
    "text_posted": 5,
    "relative_text": 4,
    "deadline_minus_30d": 3,
    "wayback_capture": 2,
    "scrape_time": 1,
    "unknown": 0,
}


def _normalize_for_sim(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").lower()
    text = NON_ALNUM_RE.sub(" ", text)
    return SPACE_RE.sub(" ", text).strip()


def _word_shingles(text: str, k: int = 3) -> set[str]:
    words = _normalize_for_sim(text).split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / len(a | b)


def _overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@dataclass
class JobCandidate:
    fetch_key: str
    original_url: str
    source: str
    bank_id: str
    bank_name: str
    ticker: Optional[str]
    bank_confidence: str
    bank_match_reason: str
    title: str
    company_name: str
    posted_date: Optional[str]
    posted_year: Optional[int]
    date_source: str
    location: str
    description_text: str
    requirements_text: str
    full_text: str
    extraction_method: str
    is_it_ops: bool
    role_category: str
    matched_role_terms: list[str]
    detected_tech_domains: str
    detected_tech_keywords: str
    wayback_timestamp: Optional[str] = None
    # Record provenance: job_posting | recruitment_notice | press_mention
    record_type: str = "job_posting"
    publisher: str = ""
    # Fintech extraction (pipeline/extract_fintech.py)
    fintech_domains: str = ""
    fintech_keywords: str = ""
    fintech_vendors: str = ""
    fintech_vendors_json: str = ""
    fintech_keywords_json: str = ""
    is_fintech_related: bool = False
    fintech_score: int = 0
    # Populated during dedup
    cluster_id: str = ""
    source_count: int = 1
    sources_all: list[str] = field(default_factory=list)
    source_urls_all: list[str] = field(default_factory=list)


def _dedup_body_text(c: "JobCandidate") -> str:
    """Body text used for near-duplicate comparison, falling back to full_text.

    NOTE: an f-string is never falsy (it is at minimum the separator space), so
    `f"{desc} {req}" or full_text` silently never fell back. Postings that carry
    only full_text would compare on empty shingles and never deduplicate.
    """
    body = f"{c.description_text} {c.requirements_text}".strip()
    return body or c.full_text


def _rank_candidate(c: JobCandidate) -> tuple[int, int, int]:
    return (
        DATE_SOURCE_PRIORITY.get(c.date_source, 0),
        1 if c.extraction_method in ("jsonld", "vietnamworks_api") else 0,
        len(c.full_text),
    )


def deduplicate_jobs(
    candidates: list[JobCandidate],
    body_jaccard_threshold: float = 0.80,
    title_plus_body_threshold: float = 0.65,
) -> list[JobCandidate]:
    """
    Deduplicates cross-posted & multi-snapshot job postings within (bank_id, posted_year).
    Collapses exact & near-duplicate postings into a single canonical JobCandidate while
    preserving provenance (source_count, sources_all, source_urls_all).
    """
    buckets: dict[tuple[str, Optional[int]], list[JobCandidate]] = defaultdict(list)
    for cand in candidates:
        buckets[(cand.bank_id, cand.posted_year)].append(cand)

    deduped: list[JobCandidate] = []

    for (bank_id, year), group in buckets.items():
        # Sort best candidates first so cluster representative is high-quality
        group_sorted = sorted(group, key=_rank_candidate, reverse=True)

        # Stage 1: Exact hash dedup on normalized title + prefix of body
        exact_clusters: list[list[JobCandidate]] = []
        exact_index: dict[str, int] = {}
        for item in group_sorted:
            sig = f"{_normalize_for_sim(item.title)}::{_normalize_for_sim(item.full_text)[:600]}"
            sig_hash = hashlib.sha1(sig.encode("utf-8")).hexdigest()
            if sig_hash in exact_index:
                exact_clusters[exact_index[sig_hash]].append(item)
            else:
                exact_index[sig_hash] = len(exact_clusters)
                exact_clusters.append([item])

        # Stage 2: Near-duplicate shingle Jaccard merge across exact cluster reps
        reps = [cl[0] for cl in exact_clusters]
        rep_body_shingles = [
            _word_shingles(_dedup_body_text(r), k=3)
            for r in reps
        ]
        rep_title_norms = [_normalize_for_sim(r.title) for r in reps]

        merged_clusters: list[list[JobCandidate]] = []
        assigned = [False] * len(exact_clusters)

        for i in range(len(exact_clusters)):
            if assigned[i]:
                continue
            assigned[i] = True
            combined = list(exact_clusters[i])
            for j in range(i + 1, len(exact_clusters)):
                if assigned[j]:
                    continue
                sim = _jaccard(rep_body_shingles[i], rep_body_shingles[j])
                ov = _overlap(rep_body_shingles[i], rep_body_shingles[j])
                min_len = min(len(rep_body_shingles[i]), len(rep_body_shingles[j]))
                same_title = bool(rep_title_norms[i] and rep_title_norms[i] == rep_title_norms[j])
                if (
                    sim >= body_jaccard_threshold
                    or (same_title and sim >= title_plus_body_threshold)
                    or (same_title and min_len >= 8 and ov >= 0.75)
                ):
                    assigned[j] = True
                    combined.extend(exact_clusters[j])
            merged_clusters.append(combined)

        # Build canonical output record per merged cluster
        for idx, cluster in enumerate(merged_clusters):
            rep = max(cluster, key=_rank_candidate)
            unique_urls = list(dict.fromkeys(c.original_url for c in cluster))
            unique_sources = list(dict.fromkeys(c.source for c in cluster))
            cluster_hash = hashlib.sha1(
                f"{bank_id}:{year}:{rep.fetch_key}".encode("utf-8")
            ).hexdigest()[:12]
            rep.cluster_id = f"{bank_id}_{year or 'unk'}_{cluster_hash}"
            rep.source_count = len(unique_urls)
            rep.sources_all = unique_sources
            rep.source_urls_all = unique_urls
            deduped.append(rep)

    deduped.sort(key=lambda c: (c.bank_id, c.posted_year or 0, c.posted_date or "", c.title))
    return deduped


def candidates_to_records(candidates: list[JobCandidate]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for c in candidates:
        rows.append(
            {
                "job_id": c.cluster_id,
                "record_type": c.record_type,
                "bank_id": c.bank_id,
                "bank_name": c.bank_name,
                "ticker": c.ticker or "",
                "bank_confidence": c.bank_confidence,
                "bank_match_reason": c.bank_match_reason,
                "posted_year": c.posted_year,
                "posted_date": c.posted_date or "",
                "date_source": c.date_source,
                "title": c.title,
                "company_name_raw": c.company_name,
                "location": c.location,
                "role_category": c.role_category,
                "is_it_ops": c.is_it_ops,
                "matched_role_terms": ";".join(c.matched_role_terms),
                "detected_tech_domains": c.detected_tech_domains,
                "detected_tech_keywords": c.detected_tech_keywords,
                "fintech_domains": c.fintech_domains,
                "fintech_keywords": c.fintech_keywords,
                "fintech_vendors": c.fintech_vendors,
                "fintech_vendors_json": c.fintech_vendors_json,
                "fintech_keywords_json": c.fintech_keywords_json,
                "is_fintech_related": c.is_fintech_related,
                "fintech_score": c.fintech_score,
                "publisher": c.publisher,
                "description_text": c.description_text,
                "requirements_text": c.requirements_text,
                "full_text": c.full_text,
                "primary_source": c.source,
                "primary_url": c.original_url,
                "source_count": c.source_count,
                "sources_all": ";".join(c.sources_all),
                "source_urls_all": json.dumps(c.source_urls_all, ensure_ascii=False),
                "extraction_method": c.extraction_method,
            }
        )
    return rows
