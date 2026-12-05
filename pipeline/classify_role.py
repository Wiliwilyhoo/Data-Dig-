from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    return unicodedata.normalize("NFC", text).lower().strip()


def _compile_phrase_regex(phrases: list[str]) -> re.Pattern[str]:
    escaped = sorted((re.escape(p.lower()) for p in phrases if p), key=len, reverse=True)
    if not escaped:
        return re.compile(r"(?!)")
    return re.compile(r"(?<!\w)(?:" + "|".join(escaped) + r")(?!\w)", re.IGNORECASE)


@dataclass
class RoleClassification:
    is_it_ops: bool
    role_category: str  # "IT_Tech", "IT_Ops", "Non_IT", "Unknown"
    matched_role_terms: list[str]
    detected_tech_domains: list[str]
    detected_tech_keywords: dict[str, list[str]]

    def tech_domains_str(self) -> str:
        return ";".join(self.detected_tech_domains)

    def tech_keywords_json(self) -> str:
        return json.dumps(self.detected_tech_keywords, ensure_ascii=False)


class RoleClassifier:
    """Classifies postings into IT/Operations vs. Non-IT and pre-tags vendor/tech keywords."""

    def __init__(self, config_path: Path | str):
        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        rc = raw.get("role_classification", {})
        self.it_title_re = _compile_phrase_regex(rc.get("it_title_strong", []))
        self.ops_title_re = _compile_phrase_regex(rc.get("ops_title_keywords", []))
        self.non_it_title_re = _compile_phrase_regex(rc.get("non_it_exclude_title", []))

        self.tech_domain_res: dict[str, re.Pattern[str]] = {}
        for domain, kws in raw.get("tech_stack_keywords", {}).items():
            self.tech_domain_res[domain] = _compile_phrase_regex(kws)

    def classify(
        self,
        title: str,
        description_text: str = "",
        requirements_text: str = "",
    ) -> RoleClassification:
        title_norm = _norm(title)
        body_norm = _norm(f"{title}\n{description_text}\n{requirements_text}")

        it_hits = list(dict.fromkeys(m.group(0).lower() for m in self.it_title_re.finditer(title_norm)))
        ops_hits = list(dict.fromkeys(m.group(0).lower() for m in self.ops_title_re.finditer(title_norm)))
        non_it_hits = list(dict.fromkeys(m.group(0).lower() for m in self.non_it_title_re.finditer(title_norm)))

        detected_keywords: dict[str, list[str]] = {}
        for domain, regex in self.tech_domain_res.items():
            hits = list(dict.fromkeys(m.group(0).lower() for m in regex.finditer(body_norm)))
            if hits:
                detected_keywords[domain] = hits

        detected_domains = list(detected_keywords.keys())
        total_tech_hits = sum(len(v) for v in detected_keywords.values())

        # Decision logic:
        # 1. Explicit Operations title ('vận hành hệ thống', 'it operations', etc.) -> IT_Ops
        # 2. Strong IT title -> IT_Tech
        # 3. Strong Non-IT title without IT/Ops title -> Non_IT
        # 4. Ambiguous title, >= 2 tech keywords in body -> IT_Tech
        if ops_hits:
            is_it_ops = True
            category = "IT_Ops"
            matched_terms = ops_hits + [h for h in it_hits if h not in ops_hits]
        elif it_hits:
            is_it_ops = True
            category = "IT_Tech"
            matched_terms = it_hits
        elif non_it_hits:
            is_it_ops = False
            category = "Non_IT"
            matched_terms = non_it_hits
        elif total_tech_hits >= 2:
            is_it_ops = True
            category = "IT_Tech"
            matched_terms = ["body_tech_signal"]
        else:
            is_it_ops = False
            category = "Non_IT" if title_norm else "Unknown"
            matched_terms = []

        return RoleClassification(
            is_it_ops=is_it_ops,
            role_category=category,
            matched_role_terms=matched_terms,
            detected_tech_domains=detected_domains,
            detected_tech_keywords=detected_keywords,
        )
