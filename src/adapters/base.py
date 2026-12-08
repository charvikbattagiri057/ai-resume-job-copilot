"""Shared helpers for Playwright adapters: screening answer generation & submit highlighting."""

from __future__ import annotations

from playwright.sync_api import Page

from src.config import GEMINI_MODEL, get_gemini_client


def generate_screening_answer(
    question: str,
    profile: dict,
    tailored_resume: dict,
    max_words: int = 90,
) -> str:
    """Generate a concise, truthful answer grounded strictly in profile and tailored resume."""
    client = get_gemini_client()
    prompt = (
        f"Answer the following internship application question concisely in <= {max_words} words.\n"
        "Be truthful, specific, and grounded ONLY in the candidate profile and tailored projects below. "
        "Do not invent metrics or experience. Output plain text only.\n\n"
        f"QUESTION: {question}\n\n"
        f"CANDIDATE PROFILE: {profile}\n\n"
        f"TAILORED RESUME PROJECTS: {tailored_resume.get('projects', [])}"
    )
    resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    return (resp.text or "").strip()


def highlight_submit_button(page: Page) -> None:
    """Visually highlight the final Submit button in the browser without clicking it."""
    page.evaluate(
        """() => {
            const candidates = Array.from(document.querySelectorAll('button, input[type="submit"]'));
            for (const el of candidates) {
                const txt = (el.innerText || el.value || '').toLowerCase();
                if (/submit|apply|send application|finish/.test(txt)) {
                    el.style.outline = '4px solid #ef4444';
                    el.style.boxShadow = '0 0 12px rgba(239, 68, 68, 0.8)';
                    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
                }
            }
        }"""
    )


def attach_resume_if_present(page: Page, pdf_path: str) -> bool:
    """Attach the tailored PDF to the first visible or present file input."""
    file_inputs = page.locator('input[type="file"]')
    if file_inputs.count() > 0:
        file_inputs.first.set_input_files(pdf_path)
        return True
    return False
