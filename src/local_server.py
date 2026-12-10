"""Local HTTP bridge server (127.0.0.1:8765) for the Chrome Extension."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from src.adapters.base import generate_screening_answer
from src.config import PROFILE_MASTER_PATH, TAILORED_RESUME_PATH, load_json
from src.tailor_resume import tailor_resume
from src.tracker import update_status, upsert_application


class CopilotBridgeHandler(BaseHTTPRequestHandler):
    """HTTP handler exposing local tailoring, Q&A, and tracker endpoints."""

    def _send_json(self, status_code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_json(200, {"ok": True})

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            profile = load_json(PROFILE_MASTER_PATH, {})
            self._send_json(200, {"status": "ok", "name": profile.get("name", "")})
            return

        if self.path == "/profile":
            profile = load_json(PROFILE_MASTER_PATH, {})
            self._send_json(200, profile)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        try:
            data = self._read_json()

            if self.path == "/tailor":
                url = (data.get("url") or "").strip()
                jd_text = (data.get("jd_text") or "").strip()
                company = data.get("company") or None
                role = data.get("role") or None
                use_gemini = data.get("use_gemini", True)

                if not jd_text and not url:
                    self._send_json(400, {"error": "Provide jd_text or url"})
                    return

                result = tailor_resume(
                    jd_input=jd_text or url,
                    company=company,
                    role=role,
                    use_gemini=use_gemini,
                )
                if url:
                    profile = load_json(PROFILE_MASTER_PATH, {})
                    upsert_application(
                        platform=urlparse(url).netloc or "browser",
                        company=result["company"],
                        role=result["role"],
                        location=profile.get("location", ""),
                        work_mode="unknown",
                        stipend_text="",
                        stipend_min_inr=0,
                        stipend_max_inr=0,
                        matched_skills=result.get("jd_keywords", []),
                        fit_score=result.get("fit_score", 0),
                        url=url,
                        pdf_path=result["pdf_path"],
                        status="TAILORED",
                    )
                self._send_json(200, result)
                return

            if self.path == "/answer":
                questions = data.get("questions") or []
                profile = load_json(PROFILE_MASTER_PATH, {})
                tailored_resume = load_json(TAILORED_RESUME_PATH, {})
                answers = [
                    {
                        "question": q,
                        "answer": generate_screening_answer(q, profile, tailored_resume),
                    }
                    for q in questions[:5]
                ]
                self._send_json(200, {"answers": answers})
                return

            if self.path == "/mark":
                url = (data.get("url") or "").strip()
                status = (data.get("status") or "APPLIED").upper()
                pdf_path = data.get("pdf_path")
                if not url:
                    self._send_json(400, {"error": "url is required"})
                    return
                update_status(url, status, pdf_path=pdf_path)
                self._send_json(200, {"ok": True, "url": url, "status": status})
                return

            self._send_json(404, {"error": "Not found"})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def log_message(self, format: str, *args) -> None:
        print(f"[bridge] {self.address_string()} - {format % args}")


def run_bridge_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Start the local HTTP bridge server for the Chrome extension."""
    server = ThreadingHTTPServer((host, port), CopilotBridgeHandler)
    print(f"[bridge] AI Resume Copilot bridge listening on http://{host}:{port}")
    print("[bridge] Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[bridge] Shutting down.")
        server.server_close()
