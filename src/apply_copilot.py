"""Playwright Application Copilot with Persistent Browser Profile & Strict HITL Gate."""

from __future__ import annotations

import os
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from src.adapters.ats_generic import fill_ats_form
from src.adapters.clipboard_assist import run_clipboard_assist
from src.adapters.indian_portals import fill_indian_portal
from src.config import (
    BROWSER_PROFILE_DIR,
    PROFILE_MASTER_PATH,
    TAILORED_RESUME_PATH,
    load_json,
)
from src.tailor_resume import tailor_resume
from src.tracker import get_queued_applications, update_status, upsert_application


def _select_adapter(url: str):
    host = urlparse(url).netloc.lower()
    if any(p in host for p in ("internshala.com", "unstop.com", "wellfound.com")):
        return fill_indian_portal
    if any(p in host for p in ("myworkdayjobs.com", "linkedin.com")):
        return run_clipboard_assist
    return fill_ats_form


def apply_to_job(
    url: str,
    jd_input: str | None = None,
    company: str | None = None,
    role: str | None = None,
    pdf_path: str | None = None,
) -> str:
    """Tailor resume (if needed), launch persistent Playwright, autofill, and pause at HITL gate."""
    profile = load_json(PROFILE_MASTER_PATH, {})
    if not pdf_path:
        jd_source = jd_input or url
        print(f"[apply] Tailoring resume for {url}...")
        tailored_meta = tailor_resume(jd_source, company=company, role=role)
        pdf_path = tailored_meta["pdf_path"]
        company = tailored_meta["company"]
        role = tailored_meta["role"]
        upsert_application(
            platform=urlparse(url).netloc,
            company=company,
            role=role,
            location=profile.get("location", ""),
            work_mode="unknown",
            stipend_text="",
            stipend_min_inr=0,
            stipend_max_inr=0,
            matched_skills=tailored_meta.get("jd_keywords", []),
            fit_score=tailored_meta.get("fit_score", 0),
            url=url,
            pdf_path=pdf_path,
            status="TAILORED",
        )

    tailored_resume = load_json(TAILORED_RESUME_PATH, {})
    adapter_fn = _select_adapter(url)
    user_data_dir = os.path.abspath(str(BROWSER_PROFILE_DIR))
    os.makedirs(user_data_dir, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=False,
            viewport={"width": 1366, "height": 840},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        result = adapter_fn(page, profile, tailored_resume, pdf_path)
        update_status(url, "READY_FOR_REVIEW", pdf_path=pdf_path)

        print("\n" + "=" * 64)
        print("HUMAN-IN-THE-LOOP (HITL) REVIEW GATE")
        print(f"URL:          {url}")
        print(f"Adapter:      {result.get('adapter')}")
        print(f"Tailored PDF: {pdf_path} (Auto-attached: {result.get('pdf_attached')})")
        if result.get("answers"):
            print("Generated Screening Answers:")
            for idx, qa in enumerate(result["answers"], 1):
                print(f"  {idx}. Q: {qa['question']}")
                print(f"     A: {qa['answer']}")
        print("=" * 64)

        user_choice = input("Review browser & press ENTER once submitted (or 's' to skip): ").strip().lower()
        final_status = "SKIPPED" if user_choice == "s" else "APPLIED"
        update_status(url, final_status, pdf_path=pdf_path)
        print(f"[apply] Updated status in tracker.db -> {final_status}")
        context.close()
        return final_status


def apply_from_queue(limit: int = 5) -> None:
    """Step through top-ranked DISCOVERED/TAILORED jobs in tracker.db."""
    queued = get_queued_applications(limit=limit)
    if not queued:
        print("[apply] No DISCOVERED or TAILORED jobs in queue. Run `python main.py scan` first.")
        return

    print(f"[apply] Found {len(queued)} queued jobs.")
    for item in queued:
        print(
            f"\nNext: {item['company']} — {item['role']} "
            f"(Fit: {item['fit_score']}%, Stipend: {item['stipend_text'] or 'N/A'})"
        )
        apply_to_job(
            url=item["url"],
            company=item["company"],
            role=item["role"],
            pdf_path=item["pdf_path"] or None,
        )
