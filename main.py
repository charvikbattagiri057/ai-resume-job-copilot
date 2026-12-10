"""CLI Orchestrator for the Local-First AI Resume Tailoring & Job Application Copilot."""

from __future__ import annotations

import argparse
import sys

from src.apply_copilot import apply_from_queue, apply_to_job
from src.ingest_projects import sync_projects
from src.job_watcher import scan_jobs
from src.local_server import run_bridge_server
from src.tailor_resume import tailor_resume
from src.tracker import list_applications


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    """Print a clean ASCII table in the terminal without extra dependencies."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    fmt = " | ".join(f"{{:<{w}}}" for w in widths)
    sep = "-+-".join("-" * w for w in widths)
    print(fmt.format(*headers))
    print(sep)
    for row in rows:
        print(fmt.format(*row))


def cmd_sync(args: argparse.Namespace) -> None:
    projects = sync_projects(use_gemini=not args.no_gemini)
    print(f"\nSynced {len(projects)} total projects:")
    rows = [
        [p["id"], p["title"][:42], ", ".join(p["domain_tags"]), p.get("source", "local")]
        for p in projects
    ]
    _print_table(["ID", "Title", "Domains", "Source"], rows)


def cmd_scan(args: argparse.Namespace) -> None:
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    modes = [m.strip() for m in args.mode.split(",") if m.strip()]
    queued = scan_jobs(
        roles=roles,
        min_stipend=args.min_stipend,
        modes=modes,
        min_score=args.min_score,
        max_evaluate=args.limit,
    )
    if not queued:
        print("\n[scan] No new internships matched your filters.")
        return

    print(f"\nQueued {len(queued)} internships in data/tracker.db:")
    rows = [
        [
            str(q["id"]),
            q["platform"],
            q["company"][:20],
            q["role"][:30],
            q["work_mode"],
            q["stipend_text"][:18] or f"{q['stipend_min_inr']}/mo",
            f"{q['fit_score']}%",
            str(q["composite_score"]),
        ]
        for q in queued
    ]
    _print_table(
        ["ID", "Platform", "Company", "Role", "Mode", "Stipend", "Fit", "Rank"],
        rows,
    )


def cmd_tailor(args: argparse.Namespace) -> None:
    result = tailor_resume(
        jd_input=args.jd,
        company=args.company,
        role=args.role,
        use_gemini=not args.no_gemini,
    )
    print("\nResume Tailored Successfully:")
    print(f"  Company:   {result['company']}")
    print(f"  Role:      {result['role']}")
    print(f"  Fit Score: {result['fit_score']}/100")
    print(f"  Reasoning: {result['fit_reasoning']}")
    print(f"  Keywords:  {', '.join(result['jd_keywords'][:10])}")
    print(f"  PDF Saved: {result['pdf_path']}")


def cmd_apply(args: argparse.Namespace) -> None:
    if args.from_queue:
        apply_from_queue(limit=args.limit)
        return
    if not args.url:
        print("Error: Provide --url <job_url> or --from-queue.", file=sys.stderr)
        sys.exit(1)
    apply_to_job(
        url=args.url,
        jd_input=args.jd,
        company=args.company,
        role=args.role,
    )


def cmd_status(args: argparse.Namespace) -> None:
    apps = list_applications(status_filter=args.filter)
    if not apps:
        print("No tracked applications found in data/tracker.db.")
        return

    rows = [
        [
            str(a["id"]),
            a["company"][:22],
            a["role"][:28],
            a["stipend_text"][:16] or (f"{a['stipend_min_inr']}/mo" if a["stipend_min_inr"] else "N/A"),
            f"{a['fit_score']}%",
            a["status"],
            a["applied_at"] or "-",
        ]
        for a in apps
    ]
    _print_table(
        ["ID", "Company", "Role", "Stipend", "Fit", "Status", "Applied At"],
        rows,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="copilot",
        description="Local-First AI Resume Tailoring & Job Application Copilot",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync GitHub repos + local hardware projects")
    p_sync.add_argument("--no-gemini", action="store_true", help="Use deterministic fallback instead of Gemini")
    p_sync.set_defaults(func=cmd_sync)

    p_scan = sub.add_parser("scan", help="Discover, normalize, and filter internships")
    p_scan.add_argument("--roles", default="SWE,AI,Embedded", help="Comma-separated role tags")
    p_scan.add_argument("--min-stipend", type=int, default=10000, help="Minimum monthly stipend in INR")
    p_scan.add_argument("--mode", default="remote,hyderabad", help="Allowed modes/locations (remote,hyderabad,any)")
    p_scan.add_argument("--min-score", type=int, default=75, help="Minimum skill fit score (0-100)")
    p_scan.add_argument("--limit", type=int, default=20, help="Max new listings to evaluate with Gemini")
    p_scan.set_defaults(func=cmd_scan)

    p_tailor = sub.add_parser("tailor", help="Tailor resume to a JD and compile 1-page Typst PDF")
    p_tailor.add_argument("--jd", required=True, help="Path to JD text file, URL, or raw JD string")
    p_tailor.add_argument("--company", default=None, help="Target company name override")
    p_tailor.add_argument("--role", default=None, help="Target role title override")
    p_tailor.add_argument("--no-gemini", action="store_true", help="Use deterministic fallback instead of Gemini")
    p_tailor.set_defaults(func=cmd_tailor)

    p_apply = sub.add_parser("apply", help="Run Playwright application copilot with HITL gate")
    p_apply.add_argument("--url", default=None, help="Job application URL")
    p_apply.add_argument("--jd", default=None, help="Path to JD file or URL (optional)")
    p_apply.add_argument("--company", default=None, help="Company name override")
    p_apply.add_argument("--role", default=None, help="Role title override")
    p_apply.add_argument("--from-queue", action="store_true", help="Step through top-ranked queued jobs")
    p_apply.add_argument("--limit", type=int, default=5, help="Max queued jobs to step through")
    p_apply.set_defaults(func=cmd_apply)

    p_status = sub.add_parser("status", help="Show tracked applications from SQLite")
    p_status.add_argument("--filter", default=None, help="Filter by status (DISCOVERED, TAILORED, APPLIED, SKIPPED)")
    p_status.set_defaults(func=cmd_status)

    p_serve = sub.add_parser("serve", help="Start local HTTP bridge (127.0.0.1:8765) for Chrome extension")
    p_serve.add_argument("--port", type=int, default=8765, help="Port for local bridge server")
    p_serve.set_defaults(func=lambda a: run_bridge_server(port=a.port))

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
