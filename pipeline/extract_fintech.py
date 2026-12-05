"""Per-record fintech keyword extraction for bank IT/Ops postings and press articles.

Separate from `classify_role.RoleClassifier` (which tags vendor/tech *stack*).
This module answers: what fintech capability does this record imply, and which
named fintech vendors does it reference?
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    return unicodedata.normalize("NFC", text).lower().strip()


def _compile_terms(terms: list[str]) -> re.Pattern[str]:
    """Word-boundary alternation over terms, longest-first so 'qr pay' beats 'qr'.

    Vietnamese text is NFC-normalized and letters like 'ố' are single word chars, so
    `\\w` boundaries behave correctly. We use lookarounds rather than `\\b` because
    several terms start/end with non-word chars ('.net', 'ui/ux', 'iso 20022').
    """
    cleaned = [t.lower().strip() for t in terms if t and t.strip()]
    if not cleaned:
        return re.compile(r"(?!)")  # never matches
    escaped = sorted((re.escape(t) for t in cleaned), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(escaped) + r")(?!\w)", re.IGNORECASE)


@dataclass
class FintechExtraction:
    """Fintech signals found in one record."""

    domains: list[str] = field(default_factory=list)
    domain_keywords: dict[str, list[str]] = field(default_factory=dict)
    vendors: list[str] = field(default_factory=list)
    vendor_groups: dict[str, list[str]] = field(default_factory=dict)
    is_fintech_related: bool = False
    fintech_score: int = 0

    def domains_str(self) -> str:
        return ";".join(self.domains)

    def vendors_str(self) -> str:
        return ";".join(self.vendors)

    def keywords_json(self) -> str:
        return json.dumps(self.domain_keywords, ensure_ascii=False)

    def vendors_json(self) -> str:
        return json.dumps(self.vendor_groups, ensure_ascii=False)

    def all_keywords_str(self) -> str:
        """Flat, human-readable keyword list for the Excel column."""
        flat: list[str] = []
        for hits in self.domain_keywords.values():
            flat.extend(hits)
        flat.extend(self.vendors)
        return ";".join(dict.fromkeys(flat))


class FintechExtractor:
    """Extracts fintech domain keywords and named fintech vendors from record text."""

    def __init__(self, config_path: Path | str):
        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        self.domain_labels: dict[str, dict[str, str]] = {}
        self.domain_res: dict[str, re.Pattern[str]] = {}
        for key, cfg in (raw.get("fintech_domains") or {}).items():
            cfg = cfg or {}
            self.domain_res[key] = _compile_terms(cfg.get("terms") or [])
            self.domain_labels[key] = {
                "vi": str(cfg.get("label_vi") or key),
                "en": str(cfg.get("label_en") or key),
            }

        self.vendor_res: dict[str, re.Pattern[str]] = {}
        self.vendor_labels: dict[str, dict[str, str]] = {}
        self._gated_groups: set[str] = set()
        for key, cfg in (raw.get("vendor_partners") or {}).items():
            cfg = cfg or {}
            self.vendor_res[key] = _compile_terms(cfg.get("terms") or [])
            self.vendor_labels[key] = {
                "vi": str(cfg.get("label_vi") or key),
                "en": str(cfg.get("label_en") or key),
            }
            if key == "ambiguous_require_context":
                self._gated_groups.add(key)

        self.context_re = _compile_terms(raw.get("context_unlock_terms") or [])
        self.press_marker_re = _compile_terms(raw.get("press_recruitment_markers") or [])

    @staticmethod
    def _hits(regex: re.Pattern[str], text: str) -> list[str]:
        return list(dict.fromkeys(m.group(0).lower() for m in regex.finditer(text)))

    def has_recruitment_marker(self, text: str) -> bool:
        """True when press text actually signals hiring, not just a fintech mention."""
        return bool(self.press_marker_re.search(_norm(text)))

    def extract(
        self,
        title: str,
        description_text: str = "",
        requirements_text: str = "",
    ) -> FintechExtraction:
        body = _norm(f"{title}\n{description_text}\n{requirements_text}")
        if not body:
            return FintechExtraction()

        domain_keywords: dict[str, list[str]] = {}
        for key, regex in self.domain_res.items():
            hits = self._hits(regex, body)
            if hits:
                domain_keywords[key] = hits

        # Ambiguous vendor names ("cake", "momo", "tima") need a finance/tech context
        # word in the same record, or ordinary Vietnamese prose produces false hits.
        has_context = bool(self.context_re.search(body))
        vendor_groups: dict[str, list[str]] = {}
        for key, regex in self.vendor_res.items():
            if key in self._gated_groups and not has_context:
                continue
            hits = self._hits(regex, body)
            if hits:
                vendor_groups[key] = hits

        vendors: list[str] = []
        for hits in vendor_groups.values():
            vendors.extend(hits)
        vendors = list(dict.fromkeys(vendors))

        score = sum(len(v) for v in domain_keywords.values()) + 2 * len(vendors)
        return FintechExtraction(
            domains=list(domain_keywords.keys()),
            domain_keywords=domain_keywords,
            vendors=vendors,
            vendor_groups=vendor_groups,
            is_fintech_related=bool(domain_keywords or vendors),
            fintech_score=score,
        )


if __name__ == "__main__":
    # Self-check: run `python -m pipeline.extract_fintech`
    cfg = Path(__file__).resolve().parent.parent / "config" / "fintech_keywords.yaml"
    ex = FintechExtractor(cfg)

    r = ex.extract(
        "Senior Backend Engineer - Digital Lending",
        "Xây dựng hệ thống loan origination, tích hợp eKYC và credit scoring.",
        "Kinh nghiệm Open API, NAPAS, VNPay. Hiểu về AML và transaction monitoring.",
    )
    assert r.is_fintech_related
    assert "digital_lending" in r.domains, r.domains
    assert "ekyc_identity" in r.domains, r.domains
    assert "payments_wallets" in r.domains, r.domains
    assert "regtech_compliance" in r.domains, r.domains
    # NAPAS is national payment infrastructure (a payments-domain keyword), not a
    # vendor choice: every bank connects to it, so it carries no concentration signal.
    assert "napas" in r.domain_keywords["payments_wallets"], r.domain_keywords
    assert "vnpay" in r.vendors, r.vendors

    # Word boundaries: "sapphire" must not match vendor "sap"; "crypto" must not
    # be found inside an unrelated longer word.
    assert not ex.extract("Sapphire Lounge Attendant", "", "").is_fintech_related

    # Ambiguous gating: "cake" alone is a dessert, not a neobank.
    plain = ex.extract("Thợ làm bánh cake", "Trang trí bánh ngọt", "")
    assert "cake" not in plain.vendors, plain.vendors
    gated = ex.extract("Product Owner", "Hợp tác với Cake by VPBank cho ví điện tử", "")
    assert any("cake" in v for v in gated.vendors), gated.vendors

    # Press marker gate
    assert ex.has_recruitment_marker("Techcombank tuyển dụng 1000 nhân sự công nghệ")
    assert not ex.has_recruitment_marker("Techcombank ra mắt ứng dụng mới")

    # Non-fintech IT role scores lower than a fintech one
    generic = ex.extract("IT Helpdesk", "Hỗ trợ máy in và mạng LAN", "")
    assert generic.fintech_score < r.fintech_score

    print("extract_fintech self-check: OK")
    print(f"  domains={r.domains}")
    print(f"  vendors={r.vendors}  score={r.fintech_score}")
