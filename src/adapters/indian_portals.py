"""Adapter for Indian internship portals: Internshala, Unstop, and Wellfound."""

from __future__ import annotations

from playwright.sync_api import Page

from src.adapters.base import (
    attach_resume_if_present,
    generate_screening_answer,
    highlight_submit_button,
)


def fill_indian_portal(
    page: Page,
    profile: dict,
    tailored_resume: dict,
    pdf_path: str,
) -> dict:
    """Open application modal (if needed), attach PDF, and answer screening questions."""
    # Click initial Apply / Proceed button if modal isn't open yet
    apply_triggers = page.locator(
        'button:has-text("Apply now"), button:has-text("Apply"), a:has-text("Apply now")'
    )
    if apply_triggers.count() > 0 and apply_triggers.first.is_visible():
        try:
            apply_triggers.first.click(timeout=4000)
            page.wait_for_timeout(1200)
        except Exception:
            pass

    attached = attach_resume_if_present(page, pdf_path)

    answers: list[dict[str, str]] = []
    textareas = page.locator("textarea")
    for idx in range(min(textareas.count(), 5)):
        ta = textareas.nth(idx)
        if not ta.is_visible():
            continue
        question = (
            ta.get_attribute("placeholder")
            or ta.get_attribute("aria-label")
            or ta.get_attribute("name")
            or "Why should we hire you for this internship?"
        )
        if "cover_letter" in question.lower() or "hire" in question.lower():
            question = "Why should we hire you for this role?"
        ans = generate_screening_answer(question, profile, tailored_resume)
        ta.fill(ans)
        answers.append({"question": question, "answer": ans})

    highlight_submit_button(page)
    return {"adapter": "indian_portals", "pdf_attached": attached, "answers": answers}
