"""Two-stage Skill- & Stipend-Filtered Job Discovery Engine."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from google.genai import types
from pydantic import BaseModel, Field

from src.config import (
    PROFILE_MASTER_PATH,
    PROJECTS_MASTER_PATH,
    SEARCH_SOURCES_PATH,
    generate_with_fallback,
    get_gemini_client,
    load_json,
)
from src.tracker import upsert_application, url_exists

PayPeriod = Literal["month", "lump_sum", "unpaid", "unlisted"]
WorkMode = Literal["remote", "hybrid", "onsite"]

DIRECT_ATS_PLATFORMS = {"greenhouse", "lever", "ashby"}


class NormalizedJobListing(BaseModel):
    """Gemini-normalized job listing with stipend & skill fit."""

    company: str
    role: str
    location: str
    work_mode: WorkMode
    stipend_text: str
    stipend_min_inr: int = Field(ge=0, description="Normalized monthly stipend minimum in INR (0 if unpaid/unlisted)")
    stipend_max_inr: int = Field(ge=0, description="Normalized monthly stipend maximum in INR")
    pay_period: PayPeriod
    matched_skills: list[str]
    missing_skills: list[str]
    fit_score: int = Field(ge=0, le=100)


def _headers() -> dict[str, str]:
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }


def build_internshala_urls(roles: list[str], modes: list[str], min_stipend: int) -> list[str]:
    """Build parameterized Internshala search URLs with native stipend & location filters."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    cfg = sources.get("internshala", {})
    if not cfg.get("enabled", True):
        return []

    base_url = cfg.get("base_url", "https://internshala.com/internships/")
    role_slugs = cfg.get("role_slugs", {})
    urls: list[str] = []

    for role in roles:
        slug = role_slugs.get(role.strip(), f"{role.strip().lower().replace(' ', '-')}-internship")
        if "remote" in modes or "work from home" in modes:
            urls.append(f"{base_url}work-from-home-{slug}/stipend-{min_stipend}/")
        if "hyderabad" in modes:
            urls.append(f"{base_url}{slug}-in-hyderabad/stipend-{min_stipend}/")
        if not modes or "any" in modes:
            urls.append(f"{base_url}{slug}/stipend-{min_stipend}/")
    return list(dict.fromkeys(urls))


def scrape_internshala(url: str, limit: int = 12) -> list[dict]:
    """Scrape internship cards from an Internshala search URL."""
    listings: list[dict] = []
    try:
        resp = requests.get(url, headers=_headers(), timeout=20)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select(".individual_internship")[:limit]
        for card in cards:
            title_el = card.select_one(".job-internship-name, h3.heading_4_5")
            comp_el = card.select_one(".company-name, .heading_6")
            loc_el = card.select_one(".locations a, #location_names")
            stipend_el = card.select_one(".stipend")
            link_el = card.select_one("a.view_detail_button, a.job-title-href")
            href = link_el.get("href", "") if link_el else ""
            if href and not href.startswith("http"):
                href = f"https://internshala.com{href}"
            if not href or not title_el:
                continue
            listings.append(
                {
                    "platform": "internshala",
                    "company": comp_el.get_text(strip=True) if comp_el else "Unknown",
                    "role": title_el.get_text(strip=True),
                    "location": loc_el.get_text(strip=True) if loc_el else "",
                    "stipend_raw": stipend_el.get_text(strip=True) if stipend_el else "",
                    "description": card.get_text(" ", strip=True)[:2500],
                    "url": href.split("?")[0],
                }
            )
    except Exception as exc:
        print(f"[scan] Internshala fetch warning ({url}): {exc}")
    return listings


def scrape_unstop(roles: list[str], limit: int = 10) -> list[dict]:
    """Fetch internship opportunities from Unstop public search API."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    api_tpl = sources.get("unstop", {}).get("api_url")
    if not api_tpl:
        return []

    listings: list[dict] = []
    for role in roles:
        try:
            url = api_tpl.format(query=quote_plus(role))
            resp = requests.get(url, headers=_headers(), timeout=15)
            if resp.status_code != 200:
                continue
            data = resp.json().get("data", {}).get("data", [])[:limit]
            for item in data:
                seo_url = item.get("seo_url") or ""
                if seo_url and not seo_url.startswith("http"):
                    seo_url = f"https://unstop.com/{seo_url.lstrip('/')}"
                if not seo_url:
                    continue
                org = item.get("organisation") or {}
                listings.append(
                    {
                        "platform": "unstop",
                        "company": org.get("name", "Unknown"),
                        "role": item.get("title", "Internship"),
                        "location": item.get("region", "") or "India",
                        "stipend_raw": str(item.get("stipend", "") or item.get("prizes", "")),
                        "description": re.sub(r"<[^>]+>", " ", item.get("details", ""))[:2500],
                        "url": seo_url,
                    }
                )
        except Exception as exc:
            print(f"[scan] Unstop fetch warning ({role}): {exc}")
    return listings


def scrape_direct_ats(roles: list[str], limit_per_board: int = 10) -> list[dict]:
    """Fetch internship postings from Greenhouse & Lever public JSON boards."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    ats = sources.get("direct_ats", {})
    listings: list[dict] = []
    role_tokens = [r.lower() for r in roles] + ["intern", "internship"]

    for board in ats.get("greenhouse", []):
        try:
            resp = requests.get(
                f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            for job in resp.json().get("jobs", []):
                title = job.get("title", "")
                if "intern" not in title.lower():
                    continue
                if role_tokens and not any(t in title.lower() for t in role_tokens):
                    continue
                listings.append(
                    {
                        "platform": "greenhouse",
                        "company": board.capitalize(),
                        "role": title,
                        "location": (job.get("location") or {}).get("name", ""),
                        "stipend_raw": "Unlisted",
                        "description": re.sub(r"<[^>]+>", " ", job.get("content", ""))[:2500],
                        "url": job.get("absolute_url", ""),
                    }
                )
                if len(listings) >= limit_per_board * 3:
                    break
        except Exception as exc:
            print(f"[scan] Greenhouse ({board}) warning: {exc}")

    for board in ats.get("lever", []):
        try:
            resp = requests.get(
                f"https://api.lever.co/v0/postings/{board}?mode=json",
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            for job in resp.json():
                title = job.get("text", "")
                if "intern" not in title.lower():
                    continue
                listings.append(
                    {
                        "platform": "lever",
                        "company": board.capitalize(),
                        "role": title,
                        "location": (job.get("categories") or {}).get("location", ""),
                        "stipend_raw": "Unlisted",
                        "description": job.get("descriptionPlain", "")[:2500],
                        "url": job.get("hostedUrl", ""),
                    }
                )
        except Exception as exc:
            print(f"[scan] Lever ({board}) warning: {exc}")

    for board in ats.get("ashby", []):
        try:
            resp = requests.get(
                f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            for job in resp.json().get("jobs", []):
                title = job.get("title", "")
                if "intern" not in title.lower():
                    continue
                listings.append(
                    {
                        "platform": "ashby",
                        "company": board.capitalize(),
                        "role": title,
                        "location": job.get("location", "") or ("Remote" if job.get("isRemote") else ""),
                        "stipend_raw": "Unlisted",
                        "description": re.sub(r"<[^>]+>", " ", job.get("descriptionHtml", ""))[:2500],
                        "url": job.get("jobUrl", ""),
                    }
                )
        except Exception as exc:
            print(f"[scan] Ashby ({board}) warning: {exc}")

    return listings


def scrape_linkedin_guest(roles: list[str], modes: list[str], limit: int = 10) -> list[dict]:
    """Fetch internship postings via LinkedIn public guest job search endpoint."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    cfg = sources.get("linkedin_guest", {})
    if not cfg.get("enabled", True):
        return []
    api_tpl = cfg.get("api_url", "")
    if not api_tpl:
        return []

    location = "Hyderabad, Telangana, India" if "hyderabad" in modes else "India"
    listings: list[dict] = []
    for role in roles:
        try:
            url = api_tpl.format(query=quote_plus(f"{role} Intern"), location=quote_plus(location))
            resp = requests.get(url, headers=_headers(), timeout=15)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for card in soup.select("li")[:limit]:
                title_el = card.select_one("h3.base-search-card__title")
                comp_el = card.select_one("h4.base-search-card__subtitle")
                loc_el = card.select_one("span.job-search-card__location")
                link_el = card.select_one("a.base-card__full-link")
                href = link_el.get("href", "").split("?")[0] if link_el else ""
                if not href or not title_el:
                    continue
                listings.append(
                    {
                        "platform": "linkedin",
                        "company": comp_el.get_text(strip=True) if comp_el else "Unknown",
                        "role": title_el.get_text(strip=True),
                        "location": loc_el.get_text(strip=True) if loc_el else location,
                        "stipend_raw": "Unlisted",
                        "description": card.get_text(" ", strip=True)[:2000],
                        "url": href,
                    }
                )
        except Exception as exc:
            print(f"[scan] LinkedIn guest warning ({role}): {exc}")
    return listings


def scrape_remotive(roles: list[str], limit: int = 10) -> list[dict]:
    """Fetch remote tech roles/internships from Remotive public JSON API."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    cfg = sources.get("remotive", {})
    if not cfg.get("enabled", True):
        return []
    api_tpl = cfg.get("api_url", "")
    if not api_tpl:
        return []

    listings: list[dict] = []
    for role in roles:
        try:
            url = api_tpl.format(query=quote_plus(f"{role} intern"))
            resp = requests.get(url, headers=_headers(), timeout=15)
            if resp.status_code != 200:
                continue
            for job in resp.json().get("jobs", [])[:limit]:
                listings.append(
                    {
                        "platform": "remotive",
                        "company": job.get("company_name", "Unknown"),
                        "role": job.get("title", "Intern"),
                        "location": job.get("candidate_required_location", "Remote"),
                        "stipend_raw": job.get("salary", "") or "Unlisted",
                        "description": re.sub(r"<[^>]+>", " ", job.get("description", ""))[:2500],
                        "url": job.get("url", ""),
                    }
                )
        except Exception as exc:
            print(f"[scan] Remotive warning ({role}): {exc}")
    return listings


def scrape_arbeitnow(roles: list[str], limit: int = 15) -> list[dict]:
    """Fetch tech internships from Arbeitnow public job board JSON API."""
    sources = load_json(SEARCH_SOURCES_PATH, {})
    cfg = sources.get("arbeitnow", {})
    if not cfg.get("enabled", True):
        return []
    api_url = cfg.get("api_url", "")
    if not api_url:
        return []

    listings: list[dict] = []
    try:
        resp = requests.get(api_url, headers=_headers(), timeout=15)
        if resp.status_code != 200:
            return []
        for job in resp.json().get("data", []):
            title = job.get("title", "")
            if "intern" not in title.lower():
                continue
            listings.append(
                {
                    "platform": "arbeitnow",
                    "company": job.get("company_name", "Unknown"),
                    "role": title,
                    "location": "Remote" if job.get("remote") else job.get("location", ""),
                    "stipend_raw": "Unlisted",
                    "description": re.sub(r"<[^>]+>", " ", job.get("description", ""))[:2500],
                    "url": job.get("url", ""),
                }
            )
            if len(listings) >= limit:
                break
    except Exception as exc:
        print(f"[scan] Arbeitnow warning: {exc}")
    return listings


def normalize_listing_with_gemini(
    raw_listing: dict,
    profile: dict,
    projects: list[dict],
) -> NormalizedJobListing:
    """Normalize stipend, work mode, and skill fit score via Gemini 2.5 Flash."""
    client = get_gemini_client()
    prompt = (
        "Analyze this internship listing against the candidate's profile and project catalog.\n"
        "Extract normalized monthly stipend in INR (convert '15k/month' -> 15000, '10,000 - 20,000 /month' -> min 10000 max 20000). "
        "If unpaid, set pay_period='unpaid' and stipend_min_inr=0. If not mentioned, set pay_period='unlisted' and stipend_min_inr=0.\n"
        "Score `fit_score` from 0 to 100 based on overlap with the candidate's skills and projects.\n\n"
        f"CANDIDATE SKILLS: {profile.get('skills', {})}\n"
        f"CANDIDATE PROJECTS: {[{'title': p.get('title'), 'domain_tags': p.get('domain_tags'), 'tech_stack': p.get('tech_stack')} for p in projects]}\n\n"
        f"LISTING:\n{raw_listing}"
    )

    resp = generate_with_fallback(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=NormalizedJobListing,
            temperature=0.1,
        ),
    )
    return NormalizedJobListing.model_validate_json(resp.text)


def passes_hard_filter(
    normalized: NormalizedJobListing,
    platform: str,
    min_stipend: int,
    allowed_modes: list[str],
    min_score: int,
) -> tuple[bool, str]:
    """Deterministic filter gate enforcing stipend, work mode, and fit score rules."""
    if normalized.pay_period == "unpaid":
        return False, "unpaid"

    if normalized.fit_score < min_score:
        return False, f"fit_score {normalized.fit_score} < {min_score}"

    if normalized.pay_period == "unlisted":
        if not (platform in DIRECT_ATS_PLATFORMS and normalized.fit_score >= 85):
            return False, "unlisted stipend on non-ATS or fit < 85"
    elif normalized.stipend_min_inr < min_stipend:
        return False, f"stipend {normalized.stipend_min_inr} < {min_stipend}"

    if allowed_modes and "any" not in allowed_modes:
        loc_lower = normalized.location.lower()
        mode_ok = (
            ("remote" in allowed_modes and normalized.work_mode == "remote")
            or ("hyderabad" in allowed_modes and ("hyderabad" in loc_lower or normalized.work_mode == "remote"))
            or ("hybrid" in allowed_modes and normalized.work_mode == "hybrid")
        )
        if not mode_ok:
            return False, f"location/mode '{normalized.location}' ({normalized.work_mode}) mismatch"

    return True, "ok"


def _is_relevant_tech_role(raw_listing: dict, roles: list[str]) -> bool:
    """Fast pre-filter before Gemini to skip obvious non-tech/sales/marketing listings."""
    text = f"{raw_listing.get('role', '')} {raw_listing.get('description', '')[:500]}".lower()
    exclude_terms = (
        "business development",
        "sales",
        "telecalling",
        "human resources",
        "hr intern",
        "social media",
        "content writing",
        "graphic design",
        "motion graphics",
        "video editing",
        "digital marketing",
        "real estate",
    )
    if any(term in raw_listing.get("role", "").lower() for term in exclude_terms):
        return False

    tech_keywords = (
        "software", "developer", "engineering", "engineer", "python", "java",
        "full stack", "full-stack", "backend", "frontend", "react", "node",
        "ai", "ml", "machine learning", "data", "embedded", "iot", "firmware",
        "vlsi", "rtl", "hardware", "pcb", "electronics", "network", "cloud",
        "sde", "swe",
    ) + tuple(r.lower() for r in roles)
    return any(k in text for k in tech_keywords)


def scan_jobs(
    roles: list[str],
    min_stipend: int = 10000,
    modes: list[str] | None = None,
    min_score: int = 75,
    max_evaluate: int = 20,
) -> list[dict]:
    """Run two-stage discovery, Gemini normalization, hard filtering, and queue into tracker.db."""
    profile = load_json(PROFILE_MASTER_PATH, {})
    projects = load_json(PROJECTS_MASTER_PATH, [])
    allowed_modes = [m.strip().lower() for m in (modes or ["remote", "hyderabad"]) if m.strip()]

    raw_listings: list[dict] = []
    for url in build_internshala_urls(roles, allowed_modes, min_stipend):
        raw_listings.extend(scrape_internshala(url))
    raw_listings.extend(scrape_unstop(roles))
    raw_listings.extend(scrape_direct_ats(roles))
    raw_listings.extend(scrape_linkedin_guest(roles, allowed_modes))
    raw_listings.extend(scrape_remotive(roles))
    raw_listings.extend(scrape_arbeitnow(roles))

    # Deduplicate by URL, skip already-tracked listings, and pre-filter non-tech roles
    seen_urls: set[str] = set()
    fresh_listings: list[dict] = []
    for item in raw_listings:
        u = item.get("url", "").strip()
        if not u or u in seen_urls or url_exists(u):
            continue
        seen_urls.add(u)
        if _is_relevant_tech_role(item, roles):
            fresh_listings.append(item)

    print(f"[scan] Found {len(fresh_listings)} new unseen listings (evaluating up to {max_evaluate})...")
    queued: list[dict] = []

    for raw in fresh_listings[:max_evaluate]:
        try:
            norm = normalize_listing_with_gemini(raw, profile, projects)
            ok, reason = passes_hard_filter(
                norm,
                platform=raw["platform"],
                min_stipend=min_stipend,
                allowed_modes=allowed_modes,
                min_score=min_score,
            )
            if not ok:
                print(f"  [-] Skipped {raw['company']} — {raw['role']}: {reason}")
                continue

            row_id = upsert_application(
                platform=raw["platform"],
                company=norm.company,
                role=norm.role,
                location=norm.location,
                work_mode=norm.work_mode,
                stipend_text=norm.stipend_text,
                stipend_min_inr=norm.stipend_min_inr,
                stipend_max_inr=norm.stipend_max_inr,
                matched_skills=norm.matched_skills,
                fit_score=norm.fit_score,
                url=raw["url"],
                status="DISCOVERED",
            )
            composite = round(norm.fit_score * 0.7 + (norm.stipend_min_inr / 1000.0) * 0.3, 1)
            queued.append(
                {
                    "id": row_id,
                    "platform": raw["platform"],
                    "company": norm.company,
                    "role": norm.role,
                    "work_mode": norm.work_mode,
                    "stipend_text": norm.stipend_text,
                    "stipend_min_inr": norm.stipend_min_inr,
                    "fit_score": norm.fit_score,
                    "composite_score": composite,
                    "url": raw["url"],
                }
            )
        except Exception as exc:
            print(f"  [!] Error evaluating {raw.get('url')}: {exc}")

    queued.sort(key=lambda x: x["composite_score"], reverse=True)
    return queued
