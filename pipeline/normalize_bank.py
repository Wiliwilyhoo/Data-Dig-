from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import yaml

BANK_CONTEXT_RE = re.compile(
    r"\b(?:ngân\s*hàng|nh\s*tmcp|tmcp|bank|banking)\b",
    re.IGNORECASE,
)


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    return unicodedata.normalize("NFC", text).lower().strip()


@dataclass
class BankEntry:
    bank_id: str
    ticker: Optional[str]
    name_vi: str
    name_en: str
    aliases: list[str]
    short_aliases_require_bank_context: list[str]
    career_domains: list[str]
    exclude_company_patterns: list[str]


@dataclass
class BankMatch:
    bank_id: Optional[str]
    bank_name: Optional[str]
    ticker: Optional[str]
    confidence: str  # "high", "medium", "low", "none"
    match_reason: str
    is_third_party_or_subsidiary: bool = False


class BankNormalizer:
    """Resolves noisy employer names / URLs / text to canonical Vietnamese bank IDs."""

    def __init__(self, config_path: Path | str):
        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        self.banks: list[BankEntry] = []
        self.domain_to_bank: dict[str, BankEntry] = {}
        self.third_party_patterns: list[str] = [
            _norm(p) for p in raw.get("third_party_company_patterns", [])
        ]

        for item in raw.get("banks", []):
            entry = BankEntry(
                bank_id=item["id"],
                ticker=item.get("ticker"),
                name_vi=item["name_vi"],
                name_en=item["name_en"],
                aliases=[_norm(a) for a in item.get("aliases", [])],
                short_aliases_require_bank_context=[
                    _norm(a) for a in item.get("short_aliases_require_bank_context", [])
                ],
                career_domains=[d.lower().strip() for d in item.get("career_domains", [])],
                exclude_company_patterns=[
                    _norm(p) for p in item.get("exclude_company_patterns", [])
                ],
            )
            self.banks.append(entry)
            for dom in entry.career_domains:
                bare_dom = dom[4:] if dom.startswith("www.") else dom
                self.domain_to_bank[bare_dom] = entry

        # Flatten all subsidiary exclusion patterns for global checks on company_name
        self.all_subsidiary_patterns: list[str] = []
        for b in self.banks:
            self.all_subsidiary_patterns.extend(b.exclude_company_patterns)

    @staticmethod
    def _contains_phrase(text: str, phrase: str) -> bool:
        if not text or not phrase:
            return False
        pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
        return re.search(pattern, text) is not None

    def _is_excluded_company(self, company_norm: str) -> bool:
        if not company_norm:
            return False
        for pat in self.third_party_patterns:
            if self._contains_phrase(company_norm, pat):
                return True
        for pat in self.all_subsidiary_patterns:
            if self._contains_phrase(company_norm, pat):
                return True
        return False

    def _match_text_against_bank(self, text_norm: str, bank: BankEntry) -> Optional[str]:
        if not text_norm:
            return None
        for pat in bank.exclude_company_patterns:
            if self._contains_phrase(text_norm, pat):
                return None
        for alias in bank.aliases:
            if self._contains_phrase(text_norm, alias):
                return f"alias:{alias}"
        if bank.short_aliases_require_bank_context and BANK_CONTEXT_RE.search(text_norm):
            for short_alias in bank.short_aliases_require_bank_context:
                if self._contains_phrase(text_norm, short_alias):
                    return f"short_alias+bank_ctx:{short_alias}"
        return None

    def resolve_by_id(self, bank_id: str, reason: str = "explicit_id") -> BankMatch:
        """Resolve a known bank ID directly, as a low-confidence attribution.

        Used for press records, where the collector queried one specific bank but
        the RSS snippet may be too short to repeat the bank's name.
        """
        wanted = (bank_id or "").strip().upper()
        for bank in self.banks:
            if bank.bank_id.upper() == wanted:
                return BankMatch(
                    bank_id=bank.bank_id,
                    bank_name=bank.name_en,
                    ticker=bank.ticker,
                    confidence="low",
                    match_reason=reason,
                )
        return BankMatch(
            bank_id=None,
            bank_name=None,
            ticker=None,
            confidence="none",
            match_reason="unknown_bank_id",
        )

    def resolve(
        self,
        company_name: str,
        original_url: str,
        title: str = "",
        full_text: str = "",
        bank_hint: Optional[str] = None,
    ) -> BankMatch:
        company_norm = _norm(company_name)
        title_norm = _norm(title)

        # 1. Official bank career portal domain -> highest confidence
        parsed_host = urlparse(original_url).netloc.lower()
        if parsed_host.startswith("www."):
            parsed_host = parsed_host[4:]
        for dom, bank in self.domain_to_bank.items():
            if parsed_host == dom or parsed_host.endswith("." + dom):
                if self._is_excluded_company(company_norm) or any(
                    self._contains_phrase(title_norm, pat) for pat in bank.exclude_company_patterns
                ):
                    return BankMatch(
                        bank_id=None,
                        bank_name=None,
                        ticker=None,
                        confidence="none",
                        match_reason="excluded_subsidiary_on_portal",
                        is_third_party_or_subsidiary=True,
                    )
                return BankMatch(
                    bank_id=bank.bank_id,
                    bank_name=bank.name_en,
                    ticker=bank.ticker,
                    confidence="high",
                    match_reason=f"career_domain:{dom}",
                    is_third_party_or_subsidiary=False,
                )

        # 2. Check third-party recruiters / outsourcing / subsidiaries on company_name
        if self._is_excluded_company(company_norm):
            return BankMatch(
                bank_id=None,
                bank_name=None,
                ticker=None,
                confidence="none",
                match_reason="excluded_third_party_or_subsidiary",
                is_third_party_or_subsidiary=True,
            )

        # 3. Match company_name directly
        if company_norm:
            for bank in self.banks:
                reason = self._match_text_against_bank(company_norm, bank)
                if reason:
                    return BankMatch(
                        bank_id=bank.bank_id,
                        bank_name=bank.name_en,
                        ticker=bank.ticker,
                        confidence="high",
                        match_reason=f"company:{reason}",
                    )

        # 4. Fallback: match title + first 400 chars of JD intro (only if not third-party)
        intro_norm = _norm(f"{title} {full_text[:400]}")
        for pat in self.third_party_patterns:
            if self._contains_phrase(intro_norm, pat):
                return BankMatch(
                    bank_id=None,
                    bank_name=None,
                    ticker=None,
                    confidence="none",
                    match_reason="excluded_third_party_in_text",
                    is_third_party_or_subsidiary=True,
                )

        for bank in self.banks:
            reason = self._match_text_against_bank(title_norm, bank)
            if reason:
                return BankMatch(
                    bank_id=bank.bank_id,
                    bank_name=bank.name_en,
                    ticker=bank.ticker,
                    confidence="medium",
                    match_reason=f"title:{reason}",
                )

        # 5. Weak fallback: bank_hint from scraper query (only if text mentions bank or alias)
        if bank_hint:
            for bank in self.banks:
                if bank.bank_id == bank_hint and self._match_text_against_bank(intro_norm, bank):
                    return BankMatch(
                        bank_id=bank.bank_id,
                        bank_name=bank.name_en,
                        ticker=bank.ticker,
                        confidence="low",
                        match_reason="intro_matches_hint",
                    )

        return BankMatch(
            bank_id=None,
            bank_name=None,
            ticker=None,
            confidence="none",
            match_reason="unmatched",
        )
