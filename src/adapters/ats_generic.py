"""Generic ATS adapter (Greenhouse, Lever, Ashby, and standard HTML forms)."""

from __future__ import annotations

from playwright.sync_api import Page

from src.adapters.base import (
    attach_resume_if_present,
    generate_screening_answer,
    highlight_submit_button,
)


def _fill_semantic_field(page: Page, patterns: list[str], value: str) -> bool:
    """Fill an input matching semantic label, placeholder, aria-label, or name."""
    if not value:
        return False
    for pat in patterns:
        loc = page.locator(
            f'input[name*="{pat}" i], input[id*="{pat}" i], '
            f'input[placeholder*="{pat}" i], input[aria-label*="{pat}" i]'
        )
        if loc.count() > 0 and loc.first.is_visible():
            loc.first.fill(value)
            return True
    return False


def fill_ats_form(
    page: Page,
    profile: dict,
    tailored_resume: dict,
    pdf_path: str,
) -> dict:
    """Autofill Greenhouse, Lever, Ashby, or standard HTML application forms."""
    contact = profile.get("contact", {})
    full_name = profile.get("name", "")
    parts = full_name.split()
    first_name = parts[0] if parts else ""
    last_name = " ".join(parts[1:]) if len(parts) > 1 else ""

    _fill_semantic_field(page, ["first_name", "first name", "fname"], first_name)
    _fill_semantic_field(page, ["last_name", "last name", "lname"], last_name)
    _fill_semantic_field(page, ["full_name", "full name", "name"], full_name)
    _fill_semantic_field(page, ["email"], contact.get("email", ""))
    _fill_semantic_field(page, ["phone", "mobile", "tel"], contact.get("phone", ""))
    _fill_semantic_field(page, ["github", "portfolio", "website"], contact.get("github", ""))
    _fill_semantic_field(page, ["location", "city"], profile.get("location", ""))

    attached = attach_resume_if_present(page, pdf_path)

    answers: list[dict[str, str]] = []
    textareas = page.locator("textarea")
    for idx in range(min(textareas.count(), 4)):
        ta = textareas.nth(idx)
        if not ta.is_visible():
            continue
        label_text = (
            ta.get_attribute("aria-label")
            or ta.get_attribute("placeholder")
            or ta.get_attribute("name")
            or f"Application Question {idx + 1}"
        )
        ans = generate_screening_answer(label_text, profile, tailored_resume)
        ta.fill(ans)
        answers.append({"question": label_text, "answer": ans})

    highlight_submit_button(page)
    return {"adapter": "ats_generic", "pdf_attached": attached, "answers": answers}
