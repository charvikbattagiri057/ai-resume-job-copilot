"""SQLite application tracker (data/tracker.db)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Literal

from src.config import TRACKER_DB_PATH

ApplicationStatus = Literal[
    "DISCOVERED",
    "TAILORED",
    "READY_FOR_REVIEW",
    "APPLIED",
    "SKIPPED",
]

VALID_STATUSES = {"DISCOVERED", "TAILORED", "READY_FOR_REVIEW", "APPLIED", "SKIPPED"}


def get_connection() -> sqlite3.Connection:
    """Return a SQLite connection with row_factory enabled and schema initialized."""
    TRACKER_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(TRACKER_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            company TEXT NOT NULL,
            role TEXT NOT NULL,
            location TEXT DEFAULT '',
            work_mode TEXT DEFAULT 'unknown',
            stipend_text TEXT DEFAULT '',
            stipend_min_inr INTEGER DEFAULT 0,
            stipend_max_inr INTEGER DEFAULT 0,
            matched_skills TEXT DEFAULT '[]',
            fit_score INTEGER DEFAULT 0,
            url TEXT NOT NULL UNIQUE,
            pdf_path TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'DISCOVERED',
            applied_at TEXT DEFAULT ''
        )
        """
    )
    conn.commit()
    return conn


def url_exists(url: str) -> bool:
    """Check whether a job URL is already tracked in tracker.db."""
    with get_connection() as conn:
        row = conn.execute("SELECT 1 FROM applications WHERE url = ?", (url,)).fetchone()
        return row is not None


def upsert_application(
    *,
    platform: str,
    company: str,
    role: str,
    location: str,
    work_mode: str,
    stipend_text: str,
    stipend_min_inr: int,
    stipend_max_inr: int,
    matched_skills: list[str],
    fit_score: int,
    url: str,
    pdf_path: str = "",
    status: ApplicationStatus = "DISCOVERED",
) -> int:
    """Insert or update an application record by unique URL and return its row id."""
    skills_json = json.dumps(matched_skills, ensure_ascii=False)
    applied_at = datetime.now().isoformat(timespec="seconds") if status == "APPLIED" else ""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO applications (
                platform, company, role, location, work_mode, stipend_text,
                stipend_min_inr, stipend_max_inr, matched_skills, fit_score,
                url, pdf_path, status, applied_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                platform = excluded.platform,
                company = excluded.company,
                role = excluded.role,
                location = excluded.location,
                work_mode = excluded.work_mode,
                stipend_text = excluded.stipend_text,
                stipend_min_inr = excluded.stipend_min_inr,
                stipend_max_inr = excluded.stipend_max_inr,
                matched_skills = excluded.matched_skills,
                fit_score = excluded.fit_score,
                pdf_path = CASE WHEN excluded.pdf_path != '' THEN excluded.pdf_path ELSE applications.pdf_path END,
                status = excluded.status
            """,
            (
                platform,
                company,
                role,
                location,
                work_mode,
                stipend_text,
                stipend_min_inr,
                stipend_max_inr,
                skills_json,
                fit_score,
                url,
                pdf_path,
                status,
                applied_at,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT id FROM applications WHERE url = ?", (url,)).fetchone()
        return int(row["id"])


def update_status(
    url: str,
    status: ApplicationStatus,
    pdf_path: str | None = None,
) -> None:
    """Update status (and optionally pdf_path / applied_at) for a tracked URL."""
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status: {status}")
    applied_at = datetime.now().isoformat(timespec="seconds") if status == "APPLIED" else ""
    with get_connection() as conn:
        if pdf_path is not None:
            conn.execute(
                """
                UPDATE applications
                SET status = ?, pdf_path = ?,
                    applied_at = CASE WHEN ? != '' THEN ? ELSE applied_at END
                WHERE url = ?
                """,
                (status, pdf_path, applied_at, applied_at, url),
            )
        else:
            conn.execute(
                """
                UPDATE applications
                SET status = ?,
                    applied_at = CASE WHEN ? != '' THEN ? ELSE applied_at END
                WHERE url = ?
                """,
                (status, applied_at, applied_at, url),
            )
        conn.commit()


def get_queued_applications(limit: int = 10) -> list[dict]:
    """Return top-ranked DISCOVERED or TAILORED applications from tracker.db."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM applications
            WHERE status IN ('DISCOVERED', 'TAILORED')
            ORDER BY (fit_score * 0.7 + MIN(stipend_min_inr / 1000.0, 100.0) * 0.3) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def list_applications(status_filter: str | None = None) -> list[dict]:
    """List all tracked applications, optionally filtered by status."""
    with get_connection() as conn:
        if status_filter:
            rows = conn.execute(
                "SELECT * FROM applications WHERE status = ? ORDER BY id DESC",
                (status_filter.upper(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM applications ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
