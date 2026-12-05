from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

from bs4 import BeautifulSoup

from .date_parser import extract_posted_date, parse_iso_datetime

WHITESPACE_RE = re.compile(r"[ \t]+")
NEWLINES_RE = re.compile(r"\n{3,}")


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [WHITESPACE_RE.sub(" ", ln).strip() for ln in text.split("\n")]
    joined = "\n".join(ln for ln in lines if ln)
    return NEWLINES_RE.sub("\n\n", joined).strip()


def strip_html_fragment(fragment: Optional[str]) -> str:
    if not fragment:
        return ""
    soup = BeautifulSoup(fragment, "lxml")
    return clean_text(soup.get_text("\n"))


@dataclass
class ParsedJob:
    fetch_key: str
    original_url: str
    source: str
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
    bank_hint: Optional[str] = None
    publisher: str = ""
    record_type: str = "job_posting"  # job_posting | recruitment_notice | press_mention


def _iter_jsonld_objects(data: Any) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if isinstance(data, dict):
        if "@graph" in data and isinstance(data["@graph"], list):
            for item in data["@graph"]:
                results.extend(_iter_jsonld_objects(item))
        else:
            results.append(data)
    elif isinstance(data, list):
        for item in data:
            results.extend(_iter_jsonld_objects(item))
    return results


JSONLD_SCRIPT_RE = re.compile(
    r"""<script[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",
    re.IGNORECASE | re.DOTALL,
)


def _extract_jobposting_jsonld_fast(raw_html: str) -> Optional[dict[str, Any]]:
    """Regex fast-path to locate JobPosting JSON-LD without parsing huge HTML DOMs."""
    for m in JSONLD_SCRIPT_RE.finditer(raw_html):
        raw = m.group(1).strip()
        if not raw or "jobposting" not in raw.lower():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for obj in _iter_jsonld_objects(parsed):
            obj_type = obj.get("@type")
            if isinstance(obj_type, list):
                is_job = any(str(t).lower() == "jobposting" for t in obj_type)
            else:
                is_job = str(obj_type).lower() == "jobposting"
            if is_job:
                return obj
    return None


def _extract_jobposting_jsonld(soup: BeautifulSoup) -> Optional[dict[str, Any]]:
    for tag in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = tag.string or tag.get_text()
        if not raw or not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for obj in _iter_jsonld_objects(parsed):
            obj_type = obj.get("@type")
            if isinstance(obj_type, list):
                is_job = any(str(t).lower() == "jobposting" for t in obj_type)
            else:
                is_job = str(obj_type).lower() == "jobposting"
            if is_job:
                return obj
    return None


def _extract_location_from_jsonld(job_ld: dict[str, Any]) -> str:
    loc = job_ld.get("jobLocation")
    if not loc:
        return ""
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, dict):
            parts = [
                addr.get("addressLocality"),
                addr.get("addressRegion"),
                addr.get("addressCountry"),
            ]
            return clean_text(", ".join(str(p) for p in parts if p))
        if isinstance(addr, str):
            return clean_text(addr)
    if isinstance(loc, str):
        return clean_text(loc)
    return ""


def _first_selector_text(soup: BeautifulSoup, selectors: list[str]) -> str:
    for sel in selectors:
        node = soup.select_one(sel)
        if node:
            txt = clean_text(node.get_text("\n"))
            if txt:
                return txt
    return ""


def _extract_sections_by_headings(full_text: str) -> tuple[str, str]:
    """Splits Vietnamese/English JD text into description and requirements blocks if headings exist."""
    req_markers = re.compile(
        r"(?im)^(?:yêu cầu(?: ứng viên| công việc)?|requirements|qualifications|kỹ năng(?: yêu cầu)?|job requirements)\b[:\s]*$"
    )
    desc_markers = re.compile(
        r"(?im)^(?:mô tả công việc|job description|responsibilities|nhiệm vụ(?: chính)?)\b[:\s]*$"
    )

    m_req = req_markers.search(full_text)
    m_desc = desc_markers.search(full_text)

    if m_req and m_desc:
        if m_desc.start() < m_req.start():
            desc = full_text[m_desc.end() : m_req.start()].strip()
            req = full_text[m_req.end() :].strip()
        else:
            req = full_text[m_req.end() : m_desc.start()].strip()
            desc = full_text[m_desc.end() :].strip()
        return desc, req
    if m_req:
        return full_text[: m_req.start()].strip(), full_text[m_req.end() :].strip()
    return full_text, ""


def _extract_vietnamworks_location(payload: dict[str, Any]) -> str:
    working_locs = payload.get("workingLocations") or payload.get("locations")
    if isinstance(working_locs, list):
        parts: list[str] = []
        for item in working_locs:
            if isinstance(item, dict):
                city = item.get("cityNameVI") or item.get("cityName") or item.get("address")
                if city:
                    parts.append(str(city))
            elif isinstance(item, str):
                parts.append(item)
        if parts:
            return clean_text(", ".join(dict.fromkeys(parts)))
    return clean_text(str(payload.get("address") or ""))


def _parse_vietnamworks_json(
    raw_json: str,
    fetch_key: str,
    original_url: str,
    source: str,
    fetched_at: Optional[str] = None,
    bank_hint: Optional[str] = None,
) -> Optional[ParsedJob]:
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or not payload.get("jobTitle"):
        return None

    title = clean_text(str(payload.get("jobTitle") or ""))
    company_name = clean_text(str(payload.get("companyName") or ""))
    location = _extract_vietnamworks_location(payload)
    description_text = strip_html_fragment(str(payload.get("jobDescription") or ""))
    requirements_text = strip_html_fragment(str(payload.get("jobRequirement") or ""))

    skills = payload.get("skills")
    if isinstance(skills, list) and skills:
        skill_names = [
            str(sk.get("skillName") if isinstance(sk, dict) else sk)
            for sk in skills
            if (isinstance(sk, dict) and sk.get("skillName")) or isinstance(sk, str)
        ]
        if skill_names:
            skills_line = clean_text("Skills: " + ", ".join(skill_names))
            requirements_text = clean_text(
                "\n".join(p for p in [requirements_text, skills_line] if p)
            )

    raw_date = (
        payload.get("approvedOn")
        or payload.get("createdOn")
        or payload.get("onlineOn")
        or payload.get("lastUpdatedOn")
    )
    dt = parse_iso_datetime(str(raw_date) if raw_date else None)
    if dt:
        posted_date = dt.strftime("%Y-%m-%d")
        posted_year: Optional[int] = dt.year
        date_source = "api_json"
    else:
        posted_date, posted_year, date_source = extract_posted_date(
            jsonld_date=None,
            text=f"{description_text}\n{requirements_text}",
            wayback_timestamp=None,
            fetched_at=fetched_at,
        )

    full_text = clean_text(
        "\n".join(part for part in [title, company_name, description_text, requirements_text] if part)
    )

    return ParsedJob(
        fetch_key=fetch_key,
        original_url=original_url,
        source=source,
        title=title,
        company_name=company_name,
        posted_date=posted_date,
        posted_year=posted_year,
        date_source=date_source,
        location=location,
        description_text=description_text,
        requirements_text=requirements_text,
        full_text=full_text,
        extraction_method="vietnamworks_api",
        bank_hint=bank_hint,
    )


PRESS_PUBLISHED_RE = re.compile(
    r'<meta\s+name="press-published"\s+content="([^"]*)"', re.IGNORECASE
)
PRESS_PUBLISHER_RE = re.compile(
    r'<meta\s+name="press-publisher"\s+content="([^"]*)"', re.IGNORECASE
)


def _parse_press_record(
    raw_html: str,
    fetch_key: str,
    original_url: str,
    source: str,
    fetched_at: Optional[str] = None,
    bank_hint: Optional[str] = None,
) -> Optional[ParsedJob]:
    """Parse an RSS-derived press record cached by collectors/press.py."""
    m_pub = PRESS_PUBLISHED_RE.search(raw_html)
    if not m_pub:
        return None
    published = html.unescape(m_pub.group(1))
    publisher_m = PRESS_PUBLISHER_RE.search(raw_html)
    publisher = html.unescape(publisher_m.group(1)) if publisher_m else ""

    soup = BeautifulSoup(raw_html, "lxml")
    title = clean_text(soup.h1.get_text() if soup.h1 else (soup.title.get_text() if soup.title else ""))
    summary_node = soup.select_one(".press-summary")
    summary = clean_text(summary_node.get_text("\n")) if summary_node else ""

    posted_date, posted_year, date_source = extract_posted_date(
        jsonld_date=None,
        text=f"{title}\n{summary}",
        wayback_timestamp=None,
        fetched_at=fetched_at,
        rfc822_date=published,
    )
    full_text = clean_text("\n".join(p for p in [title, publisher, summary] if p))
    return ParsedJob(
        fetch_key=fetch_key,
        original_url=original_url,
        source=source,
        title=title,
        company_name=publisher,
        posted_date=posted_date,
        posted_year=posted_year,
        date_source=date_source,
        location="",
        description_text=summary,
        requirements_text="",
        full_text=full_text,
        extraction_method="press_rss",
        bank_hint=bank_hint,
        publisher=publisher,
        record_type="press_mention",
    )


def parse_job_html(
    raw_html: str,
    fetch_key: str,
    original_url: str,
    source: str,
    wayback_timestamp: Optional[str] = None,
    fetched_at: Optional[str] = None,
    bank_hint: Optional[str] = None,
) -> ParsedJob:
    if source.startswith("press:"):
        parsed_press = _parse_press_record(
            raw_html=raw_html,
            fetch_key=fetch_key,
            original_url=original_url,
            source=source,
            fetched_at=fetched_at,
            bank_hint=bank_hint,
        )
        if parsed_press is not None:
            return parsed_press

    if source == "vietnamworks" or raw_html.lstrip().startswith("{"):
        parsed_api = _parse_vietnamworks_json(
            raw_json=raw_html,
            fetch_key=fetch_key,
            original_url=original_url,
            source=source,
            fetched_at=fetched_at,
            bank_hint=bank_hint,
        )
        if parsed_api is not None:
            return parsed_api

    # Fast-path: extract complete JobPosting JSON-LD without building full BeautifulSoup DOM
    fast_ld = _extract_jobposting_jsonld_fast(raw_html)
    if fast_ld:
        f_title = clean_text(str(fast_ld.get("title") or ""))
        f_org_raw = fast_ld.get("hiringOrganization")
        if isinstance(f_org_raw, dict):
            f_company = clean_text(str(f_org_raw.get("name") or ""))
        elif isinstance(f_org_raw, str):
            f_company = clean_text(f_org_raw)
        else:
            f_company = ""
        f_date = str(fast_ld.get("datePosted") or "") or None
        f_desc_raw = str(fast_ld.get("description") or "")
        if f_title and f_company and f_date and f_desc_raw:
            f_desc = strip_html_fragment(f_desc_raw)
            f_req = ""
            f_skills = fast_ld.get("skills")
            if isinstance(f_skills, list):
                f_req = clean_text(", ".join(str(s) for s in f_skills))
            elif isinstance(f_skills, str):
                f_req = strip_html_fragment(f_skills)
            if not f_req:
                desc_split, req_split = _extract_sections_by_headings(f_desc)
                if req_split:
                    f_desc = desc_split
                    f_req = req_split
            f_loc = _extract_location_from_jsonld(fast_ld)
            f_full = clean_text(
                "\n".join(p for p in [f_title, f_company, f_desc, f_req] if p)
            )
            p_date, p_year, d_src = extract_posted_date(
                jsonld_date=f_date,
                text=f_full,
                wayback_timestamp=wayback_timestamp,
                fetched_at=fetched_at,
            )
            return ParsedJob(
                fetch_key=fetch_key,
                original_url=original_url,
                source=source,
                title=f_title,
                company_name=f_company,
                posted_date=p_date,
                posted_year=p_year,
                date_source=d_src,
                location=f_loc,
                description_text=f_desc,
                requirements_text=f_req,
                full_text=f_full,
                extraction_method="jsonld",
                bank_hint=bank_hint,
            )

    soup = BeautifulSoup(raw_html, "lxml")

    job_ld = _extract_jobposting_jsonld(soup)
    extraction_method = "html_dom"

    title = ""
    company_name = ""
    location = ""
    jsonld_date: Optional[str] = None
    description_text = ""
    requirements_text = ""

    if job_ld:
        extraction_method = "jsonld"
        title = clean_text(str(job_ld.get("title") or ""))
        hiring_org = job_ld.get("hiringOrganization")
        if isinstance(hiring_org, dict):
            company_name = clean_text(str(hiring_org.get("name") or ""))
        elif isinstance(hiring_org, str):
            company_name = clean_text(hiring_org)
        jsonld_date = str(job_ld.get("datePosted") or "") or None
        location = _extract_location_from_jsonld(job_ld)
        description_text = strip_html_fragment(str(job_ld.get("description") or ""))
        skills = job_ld.get("skills")
        if isinstance(skills, list):
            requirements_text = clean_text(", ".join(str(s) for s in skills))
        elif isinstance(skills, str):
            requirements_text = strip_html_fragment(skills)

    # Remove noise tags before DOM fallback extraction
    for bad in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        bad.decompose()

    if not title:
        title = _first_selector_text(
            soup,
            [
                "h1.job-detail__info--title",
                "h1.title",
                "div.job-title h1",
                "h1",
            ],
        )
        if not title and soup.title:
            title = clean_text(soup.title.get_text())

    if not company_name:
        company_name = _first_selector_text(
            soup,
            [
                ".company-name-label a",
                ".company-name a",
                ".job-company-name",
                ".employer-name",
                "[class*='company'] a",
                "[class*='company-name']",
            ],
        )

    if not location:
        location = _first_selector_text(
            soup,
            [
                ".job-detail__info--section-content-value",
                ".location",
                "[class*='location']",
                "[class*='address']",
            ],
        )

    dom_body = _first_selector_text(
        soup,
        [
            ".job-detail__information-detail",
            ".job-description",
            "#job-description",
            ".detail-job",
            "main",
            "article",
        ],
    )
    if not dom_body:
        dom_body = clean_text(soup.get_text("\n"))

    if not description_text:
        description_text = dom_body

    if not requirements_text:
        desc_split, req_split = _extract_sections_by_headings(description_text)
        if req_split:
            description_text = desc_split
            requirements_text = req_split

    full_text = clean_text(
        "\n".join(part for part in [title, company_name, description_text, requirements_text] if part)
    )

    posted_date, posted_year, date_source = extract_posted_date(
        jsonld_date=jsonld_date,
        text=f"{dom_body}\n{full_text}",
        wayback_timestamp=wayback_timestamp,
        fetched_at=fetched_at,
    )

    return ParsedJob(
        fetch_key=fetch_key,
        original_url=original_url,
        source=source,
        title=title,
        company_name=company_name,
        posted_date=posted_date,
        posted_year=posted_year,
        date_source=date_source,
        location=location,
        description_text=description_text,
        requirements_text=requirements_text,
        full_text=full_text,
        extraction_method=extraction_method,
        bank_hint=bank_hint,
    )
