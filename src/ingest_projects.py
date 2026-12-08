"""Sync GitHub repositories and local hardware projects into data/projects_master.json."""

from __future__ import annotations

import os
import re
from typing import Literal

import requests
from google.genai import types
from pydantic import BaseModel, Field

from src.config import (
    GEMINI_MODEL,
    HARDWARE_PROJECTS_PATH,
    PROFILE_MASTER_PATH,
    PROJECTS_MASTER_PATH,
    generate_with_fallback,
    get_gemini_client,
    load_json,
    save_json,
)

DomainTag = Literal["software", "aiml", "embedded", "vlsi", "networking"]


class NormalizedProject(BaseModel):
    """Structured representation of a normalized project."""

    id: str = Field(description="URL-safe lowercase slug identifier")
    title: str = Field(description="Concise, professional project title")
    domain_tags: list[DomainTag] = Field(
        description="1 to 3 relevant domain tags from: software, aiml, embedded, vlsi, networking"
    )
    tech_stack: list[str] = Field(
        description="Ordered list of key technologies, frameworks, languages, or EDA/hardware tools"
    )
    bullets: list[str] = Field(
        min_length=3,
        max_length=3,
        description="Exactly 3 concise, high-impact resume bullets formatted as Action + Tech + Metric/Outcome",
    )


class NormalizedProjectBatch(BaseModel):
    """Batch container for Gemini structured output."""

    projects: list[NormalizedProject]


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ai-resume-job-copilot",
    }
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_github_projects(username: str) -> list[dict]:
    """Fetch public repositories and their README.md contents from GitHub."""
    url = f"https://api.github.com/users/{username}/repos"
    resp = requests.get(
        url,
        headers=_github_headers(),
        params={"per_page": 100, "sort": "updated", "type": "owner"},
        timeout=20,
    )
    resp.raise_for_status()
    repos = resp.json()

    raw_projects: list[dict] = []
    for repo in repos:
        if repo.get("fork"):
            continue
        name = repo["name"]
        readme_text = ""
        readme_resp = requests.get(
            f"https://api.github.com/repos/{username}/{name}/readme",
            headers={**_github_headers(), "Accept": "application/vnd.github.raw+json"},
            timeout=15,
        )
        if readme_resp.status_code == 200:
            readme_text = readme_resp.text[:4000]

        raw_projects.append(
            {
                "id": re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-"),
                "title": name.replace("-", " ").replace("_", " ").strip(),
                "source": "github",
                "url": repo.get("html_url", ""),
                "language": repo.get("language") or "",
                "topics": repo.get("topics") or [],
                "description": repo.get("description") or "",
                "readme_excerpt": readme_text,
                "stars": repo.get("stargazers_count", 0),
                "updated_at": repo.get("updated_at", ""),
            }
        )
    return raw_projects


def normalize_projects_with_gemini(raw_projects: list[dict]) -> list[dict]:
    """Use Gemini 2.5 Flash with Pydantic structured outputs to normalize all projects."""
    if not raw_projects:
        return []

    client = get_gemini_client()
    prompt = (
        "You are an expert technical resume writer for an ECE + Software/AI/Embedded/VLSI undergraduate.\n"
        "Normalize each of the following raw projects into structured resume-ready entries.\n"
        "Rules:\n"
        "1. Preserve the exact `id` from each input project.\n"
        "2. Assign 1-3 accurate `domain_tags` from: software, aiml, embedded, vlsi, networking.\n"
        "3. Extract a clean `tech_stack` list (tools, languages, protocols, hardware, simulators).\n"
        "4. Write EXACTLY 3 resume bullets per project in `Action + Tech + Metric/Outcome` format.\n"
        "   - Do NOT invent fake metrics or fabricated numbers; if a quantitative metric is not explicitly in the source, "
        "state concrete technical outcomes (e.g., latency reduction, automated netlist verification, real-time telemetry, 64-partial-product architecture, etc.).\n"
        "5. Keep each bullet under 26 words, starting with a strong action verb.\n\n"
        f"RAW PROJECTS:\n{raw_projects}"
    )

    response = generate_with_fallback(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=NormalizedProjectBatch,
            temperature=0.2,
        ),
    )

    parsed = NormalizedProjectBatch.model_validate_json(response.text)
    raw_by_id = {p["id"]: p for p in raw_projects}

    normalized: list[dict] = []
    for proj in parsed.projects:
        item = proj.model_dump()
        orig = raw_by_id.get(proj.id, {})
        item["source"] = orig.get("source", "local")
        if orig.get("url"):
            item["url"] = orig["url"]
        if orig.get("updated_at"):
            item["updated_at"] = orig["updated_at"]
        normalized.append(item)

    return normalized


def sync_projects(use_gemini: bool = True) -> list[dict]:
    """Fetch GitHub repos, merge with local hardware_projects.json, normalize, and save."""
    profile = load_json(PROFILE_MASTER_PATH, {})
    username = profile.get("contact", {}).get("github_username", "charvikbattagiri057")

    github_projects: list[dict] = []
    try:
        github_projects = fetch_github_projects(username)
        print(f"[sync] Fetched {len(github_projects)} public GitHub repositories for '{username}'.")
    except Exception as exc:
        print(f"[sync] Warning: GitHub fetch failed ({exc}). Continuing with local hardware projects.")

    hardware_raw = load_json(HARDWARE_PROJECTS_PATH, [])
    local_projects = [
        {**item, "source": "local"}
        for item in hardware_raw
    ]
    print(f"[sync] Loaded {len(local_projects)} local hardware/academic projects.")

    # Deduplicate by id (local hardware projects take precedence if id collides, or keep both)
    merged_by_id: dict[str, dict] = {}
    for proj in github_projects + local_projects:
        merged_by_id[proj["id"]] = proj
    merged = list(merged_by_id.values())

    if use_gemini:
        print(f"[sync] Normalizing {len(merged)} projects with {GEMINI_MODEL}...")
        normalized = normalize_projects_with_gemini(merged)
    else:
        normalized = _fallback_normalize(merged)

    save_json(PROJECTS_MASTER_PATH, normalized)
    print(f"[sync] Saved {len(normalized)} normalized projects to {PROJECTS_MASTER_PATH}.")
    return normalized


def _fallback_normalize(raw_projects: list[dict]) -> list[dict]:
    """Deterministic fallback normalization if Gemini is explicitly disabled."""
    tag_map = {
        "iot": "embedded",
        "embedded": "embedded",
        "vlsi": "vlsi",
        "cmos": "vlsi",
        "network": "networking",
        "sdn": "networking",
        "ai": "aiml",
        "ml": "aiml",
        "signal": "aiml",
        "web": "software",
        "full-stack": "software",
    }
    results = []
    for p in raw_projects:
        domain_str = f"{p.get('domain', '')} {p.get('title', '')} {p.get('description', '')}".lower()
        tags = sorted({v for k, v in tag_map.items() if k in domain_str}) or ["software"]
        tech = p.get("tech_stack") or ([p["language"]] if p.get("language") else ["Python"])
        desc = p.get("description") or f"Developed {p['title']} using {', '.join(tech[:3])}."
        results.append(
            {
                "id": p["id"],
                "title": p["title"],
                "domain_tags": tags[:3],
                "tech_stack": tech,
                "bullets": [
                    desc,
                    f"Implemented core system architecture utilizing {', '.join(tech[:4])}.",
                    "Validated functionality through structured testing and end-to-end verification.",
                ],
                "source": p.get("source", "local"),
                **({"url": p["url"]} if p.get("url") else {}),
            }
        )
    return results


if __name__ == "__main__":
    sync_projects()
