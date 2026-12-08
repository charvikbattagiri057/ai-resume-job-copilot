"""Shared configuration, path constants, and Gemini client initialization."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"
TAILORED_RESUMES_DIR = OUTPUT_DIR / "tailored_resumes"
BROWSER_PROFILE_DIR = BASE_DIR / "browser_profile"

PROFILE_MASTER_PATH = DATA_DIR / "profile_master.json"
HARDWARE_PROJECTS_PATH = DATA_DIR / "hardware_projects.json"
PROJECTS_MASTER_PATH = DATA_DIR / "projects_master.json"
TAILORED_RESUME_PATH = DATA_DIR / "tailored_resume.json"
SEARCH_SOURCES_PATH = DATA_DIR / "search_sources.json"
TRACKER_DB_PATH = DATA_DIR / "tracker.db"
TYPST_TEMPLATE_PATH = TEMPLATES_DIR / "resume_template.typ"

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

load_dotenv(BASE_DIR / ".env")


def get_gemini_client() -> genai.Client:
    """Return an initialized Google GenAI client using GEMINI_API_KEY."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it to your .env file or environment variables."
        )
    return genai.Client(api_key=api_key)


def load_json(path: Path, default: Any = None) -> Any:
    """Load JSON from disk, returning `default` if the file does not exist."""
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    """Write JSON to disk with UTF-8 encoding and clean indentation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
