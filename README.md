# Local-First AI Resume Tailoring & Job Application Copilot

A modular, local-first Python CLI agent built for Windows 11 that:
1. Syncs public GitHub repositories and local hardware/VLSI/embedded projects into a normalized master catalog.
2. Dynamically tailors a single-page, ATS-parseable **Typst** resume PDF to any Job Description (JD) using **Gemini 2.5 Flash** structured outputs (`google-genai` + Pydantic).
3. Discovers, normalizes, and filters internships by **skill fit score**, **work mode**, and **minimum monthly stipend** (default `₹10,000/month`) into a local SQLite tracker (`data/tracker.db`).
4. Automates form-filling and screening-question drafting via **Playwright** with a persistent browser profile (`browser_profile/`) and a **strict Human-in-the-Loop (HITL) safety gate** before final submission.

---

## Architecture & Data Flow

```text
GitHub REST API + data/hardware_projects.json
        │
        ▼  (src/ingest_projects.py + Gemini 2.5 Flash)
data/projects_master.json + data/profile_master.json
        │
        ├──► src/job_watcher.py ──► data/tracker.db (DISCOVERED)
        │       (Internshala, Unstop, Greenhouse, Lever)
        │
        ├──► src/tailor_resume.py ──► data/tailored_resume.json
        │       (Top 4 projects + JD-mirrored bullets & skills)
        │               │
        │               ▼  (Typst CLI)
        │       output/tailored_resumes/<Company>_<Role>_<YYYYMMDD>.pdf
        │
        └──► src/apply_copilot.py (Playwright Persistent Context)
                ├── src/adapters/ats_generic.py     (Greenhouse, Lever, Ashby)
                ├── src/adapters/indian_portals.py  (Internshala, Unstop, Wellfound)
                └── src/adapters/clipboard_assist.py(Workday, LinkedIn Easy Apply)
                        │
                        ▼  [HITL Gate: Highlight Submit & Pause]
                data/tracker.db (APPLIED / SKIPPED)
```

---

## Project Structure

- `main.py` — Unified CLI orchestrator (`sync`, `scan`, `tailor`, `apply`, `status`).
- `src/config.py` — Path constants, `.env` loading, and `google-genai` client initialization.
- `src/ingest_projects.py` — Fetches public GitHub repos + `README.md`, merges `data/hardware_projects.json`, and normalizes into `data/projects_master.json`.
- `src/tailor_resume.py` — Parses JD text/URL, selects top 4 domain-matched projects, writes `data/tailored_resume.json`, and compiles PDF via `typst compile`.
- `templates/resume_template.typ` — Single-page, ATS-parseable Typst template reading `data/tailored_resume.json`.
- `src/job_watcher.py` — Two-stage job discovery (native portal filters + Gemini normalization + deterministic stipend/mode/score gate).
- `src/tracker.py` — SQLite CRUD layer for `data/tracker.db`.
- `src/apply_copilot.py` & `src/adapters/` — Persistent Playwright launcher, platform adapters, and HITL review gate.

---

## Setup (Windows 11)

1. **Install Typst CLI** (if not already installed):
   ```powershell
   winget install --id Typst.Typst -e
   ```
2. **Create `.venv` and install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   playwright install chromium
   ```
3. **Configure `.env`:**
   ```powershell
   Copy-Item .env.example .env
   # Edit .env and add your GEMINI_API_KEY
   ```

---

## Usage

### 1. Sync Master Project Catalog
```powershell
python main.py sync
```

### 2. Scan & Filter Internships
```powershell
python main.py scan --roles "SWE,AI,Embedded" --min-stipend 10000 --mode "remote,hyderabad" --min-score 75
```

### 3. Tailor Resume for a Specific JD
```powershell
python main.py tailor --jd path/to/jd.txt --company "Acme" --role "AI Intern"
```

### 4. Launch Application Copilot (HITL)
```powershell
# Apply to a single URL
python main.py apply --url "https://boards.greenhouse.io/..." --jd path/to/jd.txt

# Or step through top-ranked queued jobs in tracker.db
python main.py apply --from-queue
```

### 5. View Application Tracker
```powershell
python main.py status
```

### 6. Chrome Extension (Use in Your Regular Chrome Browser)
1. Start the local bridge server:
   ```powershell
   python main.py serve
   ```
2. Open `chrome://extensions` in Chrome, enable **Developer mode** (top-right), click **Load unpacked**, and select the `chrome_extension/` folder.
3. Open any job posting on Internshala, LinkedIn, Unstop, Greenhouse, Lever, or Ashby, click the **AI Resume & Job Copilot** extension icon, then click **1. Tailor PDF** -> **2. Autofill (HITL)** -> attach your tailored PDF -> click Submit -> click **Mark Applied**.
