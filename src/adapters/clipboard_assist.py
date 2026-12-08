"""Clipboard-assisted fallback adapter for Workday & LinkedIn Easy Apply."""

from __future__ import annotations

import pyperclip
from playwright.sync_api import Page

from src.adapters.base import generate_screening_answer, highlight_submit_button


def run_clipboard_assist(
    page: Page,
    profile: dict,
    tailored_resume: dict,
    pdf_path: str,
) -> dict:
    """Prepare tailored pitch in Windows clipboard for anti-bot/complex portals."""
    pitch = generate_screening_answer(
        "Write a concise 3-4 sentence introduction and why I am a strong fit for this role.",
        profile,
        tailored_resume,
        max_words=80,
    )
    try:
        pyperclip.copy(pitch)
        copied = True
    except Exception:
        copied = False

    highlight_submit_button(page)
    return {
        "adapter": "clipboard_assist",
        "pdf_attached": False,
        "clipboard_copied": copied,
        "pdf_path_for_manual_upload": pdf_path,
        "answers": [{"question": "Tailored Intro Pitch (in clipboard)", "answer": pitch}],
    }
