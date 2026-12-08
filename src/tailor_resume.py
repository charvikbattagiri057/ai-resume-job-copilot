"""Dynamic AI Resume Tailoring Engine using Gemini 2.5 Flash + Typst."""

from __future__ import annotations

import re
import subprocess
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from google.genai import types
from pydantic import BaseModel, Field

from src.config import (
    BASE_DIR,
    GEMINI_MODEL,
    PROFILE_MASTER_PATH,
    PROJECTS_MASTER_PATH,
    TAILORED_RESUME_PATH,
    TAILORED_RESUMES_DIR,
    TYPST_TEMPLATE_PATH,
    get_gemini_client,
    load_json,
    save_json,
)


class TailoredProject(BaseModel):
    """A selected and tailored project entry."""

    id: str
    title: str
    tech_stack: list[str]
    bullets: list[str] = Field(min_length=3, max_length=3)


class SkillGroup(BaseModel):
    """Reordered skill category for the resume."""

    category: str
    items: list[str]


class TailoredResumeOutput(BaseModel):
    """Structured Gemini output for tailoring a resume to a JD."""

    company: str = Field(description="Target company name")
    role: str = Field(description="Target internship/job role title")
    fit_score: int = Field(ge=0, le=100, description="Skill & domain fit score (0-100)")
    fit_reasoning: str = Field(description="1-2 sentence explanation of the fit score")
    jd_keywords: list[str] = Field(description="Key technical keywords extracted from the JD")
    skills: list[SkillGroup] = Field(
        description="Reordered skill groups prioritizing JD-relevant skills first"
    )
    selected_projects: list[TailoredProject] = Field(
        min_length=4,
        max_length=4,
        description="Top 4 projects matching the JD domain with truthfully tailored bullets",
    )


def fetch_jd_from_url(url: str) -> str:
    """Fetch and clean text content from a job description URL."""
    resp = requests.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        timeout=20,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text(separator="\n").splitlines()]
    return "\n".join(line for line in lines if line)[:12000]


def resolve_jd_input(jd_input: str) -> str:
    """Resolve JD from a file path, URL, or raw text string."""
    stripped = jd_input.strip()
    if stripped.startswith(("http://", "https://")):
        return fetch_jd_from_url(stripped)
    candidate_path = Path(stripped)
    if candidate_path.exists() and candidate_path.is_file():
        return candidate_path.read_text(encoding="utf-8")
    return stripped


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip())
    return cleaned.strip("_") or "Unknown"


def _find_typst_binary() -> str:
    """Locate the typst CLI binary, including standard Windows WinGet install paths."""
    import os
    import shutil

    found = shutil.which("typst")
    if found:
        return found
    local_app_data = os.getenv("LOCALAPPDATA", "")
    if local_app_data:
        winget_dir = Path(local_app_data) / "Microsoft" / "WinGet"
        winget_link = winget_dir / "Links" / "typst.exe"
        if winget_link.exists():
            return str(winget_link)
        packages_dir = winget_dir / "Packages"
        if packages_dir.exists():
            for candidate in packages_dir.glob("Typst.Typst*/**/typst.exe"):
                return str(candidate)
    return "typst"


def compile_typst_resume(output_pdf_path: Path) -> Path:
    """Compile templates/resume_template.typ into a PDF using Typst CLI."""
    output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        _find_typst_binary(),
        "compile",
        "--root",
        str(BASE_DIR),
        str(TYPST_TEMPLATE_PATH),
        str(output_pdf_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"Typst compilation failed (exit {result.returncode}):\n{result.stderr or result.stdout}"
        )
    return output_pdf_path


def tailor_resume(
    jd_input: str,
    company: str | None = None,
    role: str | None = None,
    use_gemini: bool = True,
) -> dict:
    """Tailor resume to JD, write data/tailored_resume.json, and compile Typst PDF."""
    profile = load_json(PROFILE_MASTER_PATH)
    projects = load_json(PROJECTS_MASTER_PATH)
    if not profile:
        raise RuntimeError(f"Missing {PROFILE_MASTER_PATH}.")
    if not projects:
        raise RuntimeError(
            f"Missing or empty {PROJECTS_MASTER_PATH}. Run `python main.py sync` first."
        )

    jd_text = resolve_jd_input(jd_input)
    if use_gemini:
        client = get_gemini_client()

        prompt = (
            "You are an expert technical resume writer and ATS optimization specialist.\n"
            "Tailor the candidate's resume to the target Job Description (JD) below.\n\n"
            "STRICT RULES:\n"
            "1. NEVER fabricate experience, tools, metrics, or projects. Every skill and project claim must be strictly grounded in the candidate's profile and master project catalog.\n"
            "2. Select EXACTLY 4 projects from PROJECTS_MASTER that best match the JD domain:\n"
            "   - For SWE / Full-Stack / AI-ML / Networking roles, prioritize software, aiml, and networking projects.\n"
            "   - For Embedded / IoT / VLSI / Hardware / Signal Processing roles, prioritize embedded, vlsi, and signal-processing projects.\n"
            "3. Rewrite each selected project's 3 bullets (Action + Tech + Metric/Outcome, <= 24 words each so the resume fits cleanly on 1 page) to mirror JD keywords truthfully.\n"
            "4. Reorder the candidate's skills into concise categories (e.g., 'Languages & Frameworks', 'AI/ML & Data', 'Embedded, Hardware & VLSI', 'Tools & Platforms') placing JD-matching skills first.\n"
            "5. Compute an honest `fit_score` (0-100) based on skill/project overlap.\n"
            f"6. Company override: {company or 'Extract from JD'}\n"
            f"7. Role override: {role or 'Extract from JD'}\n\n"
            f"CANDIDATE PROFILE:\n{profile}\n\n"
            f"PROJECTS_MASTER:\n{projects}\n\n"
            f"JOB DESCRIPTION:\n{jd_text}"
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TailoredResumeOutput,
                temperature=0.2,
            ),
        )
        tailored = TailoredResumeOutput.model_validate_json(response.text)
    else:
        tailored = _fallback_tailor(jd_text, profile, projects, company, role)
    final_company = company or tailored.company
    final_role = role or tailored.role

    contact = profile.get("contact", {})
    resume_payload = {
        "meta": {
            "company": final_company,
            "role": final_role,
            "fit_score": tailored.fit_score,
            "fit_reasoning": tailored.fit_reasoning,
            "jd_keywords": tailored.jd_keywords,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        },
        "header": {
            "name": profile["name"],
            "location": profile["location"],
            "email": contact.get("email", ""),
            "phone": contact.get("phone", ""),
            "github": contact.get("github", ""),
        },
        "education": profile.get("education", []),
        "skills": [g.model_dump() for g in tailored.skills],
        "projects": [p.model_dump() for p in tailored.selected_projects],
        "certifications": profile.get("certifications", []),
    }

    save_json(TAILORED_RESUME_PATH, resume_payload)

    date_str = datetime.now().strftime("%Y%m%d")
    pdf_filename = f"{_slugify(final_company)}_{_slugify(final_role)}_{date_str}.pdf"
    pdf_path = TAILORED_RESUMES_DIR / pdf_filename
    compile_typst_resume(pdf_path)

    return {
        "company": final_company,
        "role": final_role,
        "fit_score": tailored.fit_score,
        "fit_reasoning": tailored.fit_reasoning,
        "jd_keywords": tailored.jd_keywords,
        "pdf_path": str(pdf_path),
        "json_path": str(TAILORED_RESUME_PATH),
    }


def _fallback_tailor(
    jd_text: str,
    profile: dict,
    projects: list[dict],
    company: str | None,
    role: str | None,
) -> TailoredResumeOutput:
    """Deterministic keyword-scoring fallback for offline dry-run verification."""
    jd_lower = jd_text.lower()
    scored: list[tuple[int, dict]] = []
    for p in projects:
        tokens = p.get("tech_stack", []) + p.get("domain_tags", []) + p.get("title", "").split()
        hits = sum(1 for t in tokens if t.lower() in jd_lower)
        scored.append((hits, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    top4 = [
        TailoredProject(
            id=p["id"],
            title=p["title"],
            tech_stack=p["tech_stack"][:6],
            bullets=p["bullets"][:3],
        )
        for _, p in scored[:4]
    ]
    sw_skills = profile.get("skills", {}).get("software_aiml", [])
    hw_skills = profile.get("skills", {}).get("hardware_embedded_vlsi", [])
    all_skills = sw_skills + hw_skills
    matched = [s for s in all_skills if s.lower() in jd_lower]
    fit = min(95, max(65, 60 + len(matched) * 4))
    return TailoredResumeOutput(
        company=company or "SampleCorp",
        role=role or "Software Engineering Intern",
        fit_score=fit,
        fit_reasoning=f"Matched {len(matched)} profile skills against JD keywords (offline dry-run).",
        jd_keywords=matched[:12] or ["Python", "Node.js", "PostgreSQL", "PyTorch"],
        skills=[
            SkillGroup(category="Software & AI/ML", items=sw_skills),
            SkillGroup(category="Hardware, Embedded & VLSI", items=hw_skills),
        ],
        selected_projects=top4,
    )
