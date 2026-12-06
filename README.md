# Meet Role Feed 2.0

A personal job feed for analytics, data science and applied AI roles in the Mumbai metro area, now with a local **job application assistant**:

**Job discovery → job analysis → Technical Skills tailoring → Auto Apply → your review → approved submission →
application tracking.**

The collector reads openings straight from each company's own careers portal. The local app opens a job's
official application page in a real browser, fills it from your profile, resume and saved answers, asks you only
what it can't know, and stops at the portal's review page. **Nothing is ever submitted until you approve the exact
answers, resume and declarations**, and that rule is enforced in code, not in a setting.

Everything runs on your machine (`http://localhost:8000`). Your resume, profile, database and browser sign-ins
stay in `private/`, which is gitignored.

> Status: the full flow is tested end to end against local mock copies of Workday, Greenhouse and Lever. It has
> **not yet been run on live career sites**. See [docs/ATS_COMPATIBILITY.md](docs/ATS_COMPATIBILITY.md).

## Quick start

Needs Python 3.11+ (tested on 3.13). Chromium is installed by Playwright.
On Linux, if Chromium reports missing system libraries, activate the virtual environment and run
`python -m playwright install-deps chromium`.

**Linux / macOS**
```
bash scripts/setup.sh
. .venv/bin/activate
python scripts/init_private.py --resume path/to/your/base_resume.json   # your resume JSON, kept in private/
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

**Windows (PowerShell)**
```
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
.\.venv\Scripts\Activate.ps1
python scripts\init_private.py --resume path\to\your\base_resume.json
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Then open **http://localhost:8000**.

A fresh clone has an empty feed. Use the [collector](#update-and-view-the-feed) to populate it,
or run the [mock demo](#first-run-checklist) to try the app with synthetic jobs and a resume.

Manual setup, if you prefer:
```
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env                                  # optional: LLM endpoint, limits
python scripts/init_private.py --resume path/to/base_resume.json [--resume-pdf path/to/resume.pdf]
alembic upgrade head                                  # the app also runs this on startup
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

If you still have `web/config/base_resume.json` from the static page, it is moved into `private/` automatically.

### First run checklist

1. **Profile tab**: fill what a resume doesn't say: current and expected CTC, notice period, work authorisation,
   preferred cities, relocation, "how did you hear". Add skills you genuinely have but your resume doesn't show
   under *approved extra skills* (tailoring only adds skills it can back up). Upload a structured base resume
   from this tab using the downloadable JSON template. Supply the original PDF separately with
   `python scripts/init_private.py --resume-pdf path/to/resume.pdf` if you want it used for the Original option.
   Save a general reason for changing jobs or a general hiring-team message in the profile. Use **Answers**
   to save other replies or restrict a reply to a company.
2. **LLM (optional)**: set `LLM_MODEL`, `LLM_BASE_URL` in `.env` and store the key with
   `python scripts/init_private.py --store-api-key` (OS keyring) or `OPENAI_API_KEY` in `.env`. Any
   OpenAI-compatible endpoint works, including a local Ollama or LM Studio. When enabled, the app sends job and
   selected resume or profile context to the configured provider. See [docs/SECURITY.md](docs/SECURITY.md) for
   details. Without a provider, the app asks you to answer questions it cannot resolve locally.
3. **Try it safely first**: `python scripts/demo_mock_portals.py` runs the app on http://127.0.0.1:8001 against
   mock portals with a synthetic resume. Nothing real is touched.

## Using Auto Apply

1. Press **Auto Apply** on a job. A Chromium window opens on the official application page (it stays visible:
   you can watch everything).
2. If the portal needs a sign-in, an email code or a CAPTCHA, the app pauses. Do it in that window and press
   **Continue**. Passwords and codes are never filled for you; your sign-in persists for next time.
3. The app prepares a tailored resume from the base resume and the listing's job description before opening
   the portal. It fills each page, uploads the selected PDF and moves through recognized steps. Live progress
   shows in the panel. If tailoring fails, the workflow stops so you can fix the resume or explicitly choose Original.
4. Required questions it can't answer from your data and legal declarations appear as a short form. Answers
   you choose to remember are reused when the context matches. Company-interest answers collected during an
   application are scoped to its employer and role. CTC and notice period answers expire after 30 days.
   With an LLM configured, Auto Apply can also match an unfamiliar yes/no question to a reusable saved question.
   It sends the question wording to the model and fills the saved answer locally. These matches are flagged for
   review. Unanswered optional fields can stay blank.
5. At the portal's review page you see every answer with its source, warnings, the resume (with a PDF preview
   and the keyword change report) and each declaration's exact wording. Edit, switch to your original resume,
   re-check the page, or cancel.
6. **Approve and submit**: a single-use approval bound to exactly what you reviewed. If anything changes on the
   page after that, the approval is void and you review again. The app clicks Submit once and reports
   *Submitted* only when the portal shows a confirmation; otherwise *Unverified*, and you check the portal.
7. The **Tracker** tab lists every application; record interviews, rejections and offers there.

Unsupported portals open in **assisted mode**: recognised fields are filled and you finish in the browser.
If you submit there, use **I submitted in the portal. Check confirmation** to record the result. The tracker
shows the workflow outcome and lets you record later hiring stages manually.

## Resume tailoring

Only the **Technical Skills** section changes. Skills are added only when your projects or experience already show
them (or you approved them on your profile); irrelevant ones may be removed; Projects, Experience, Education and
everything else stay byte-for-byte identical, and the app checks that before using a tailored resume. Each
tailored PDF is saved as `<YourName>_<Company>_<DA|BA|DS>.pdf` in `private/generated_resumes/` with a report of
added, removed and unsupported keywords. You can always choose the original resume instead.

The feed dropdowns cover posting date, status, city, designation, company and specialty. Select **All dates**
with **Open** to see every saved opening. The local app also offers a **Shortlist priority** filter. That
estimate compares skills in the base resume and verified employment dates with the listed requirements.

## Tests, lint, evaluation

```
pip install -r requirements-dev.txt
pytest                         # unit, security, integration and end-to-end tests on mock portals
pytest -m "not e2e"            # without the browser tests
ruff check backend tests tools scripts
mypy backend
python tools/evaluate_agent.py # per-ATS metrics on mock portals, see docs/EVALUATION.md
```

If Playwright can't find its browser, set `BROWSER_EXECUTABLE` to a Chromium binary or `BROWSER_CHANNEL=chrome`
to use your installed Chrome.

## Documentation

- [docs/CLOUD_RUN.md](docs/CLOUD_RUN.md): deploy the private job dashboard on GCP Cloud Run.
- [docs/HOSTED_FEATURES.md](docs/HOSTED_FEATURES.md): switch on resume tailoring on the hosted dashboard, and why Auto Apply stays local.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, workflow graph, data model, API.
- [docs/SECURITY.md](docs/SECURITY.md): approval enforcement, declarations, URL policy, LLM safety, privacy.
- [docs/ATS_COMPATIBILITY.md](docs/ATS_COMPATIBILITY.md): what is supported, mock-tested and live-tested.
- [docs/EVALUATION.md](docs/EVALUATION.md): metrics and the latest mock results.

## What's in here

| Path | What it is |
|---|---|
| `collector/collector.py` | The collector. Python 3 standard library only, no installs. |
| `collector/ats_config.json` | The companies: which hiring system each one uses, its host, site id and cities. Edit this to add or drop companies. |
| `collector/browser_check.js` | Opens each apply link in headless Chromium and reports dead or closed postings (for sites that block plain HTTP checks). |
| `collector/workday_browser_search.js` | Searches Workday sites that answer the collector with a Cloudflare challenge, through a real browser. |
| `collector/mcp_collector.py` | Alternate collector: Job Seek MCP (primary) + freehire.me (fallback) for the Mumbai-tagged companies in `data/company_scores.csv`. See [MCP job radar](#mcp-job-radar-artifact-page) below. |
| `tools/build_feed_json.py` | Turns collector output into `web/data/jobs.json` and `meta.json` for the page. |
| `tools/classify_jobs.py` | Classifies `mcp_collector.py` output into Data Analyst / Business Analyst / Data Scientist, drops the rest, scores each opening against the resume. |
| `tools/build_artifact.py` | Builds `web/artifact/index.html` from `data/job_listings_data.csv`. |
| `tools/evaluate_agent.py` | Evaluation of Auto Apply against the mock portals, per ATS. |
| `backend/` | The local FastAPI app: workflow, browser automation, ATS adapters, tailoring, database. |
| `migrations/`, `alembic.ini` | Database schema (Alembic). |
| `web/index.html` | The feed page and resume-tailoring panel. |
| `web/artifact/` | The standalone, public "Analytics Job Radar" page (template + built `index.html`) — see below. |
| `web/assets/` | Auto Apply, tracker, profile and answer-memory panels for the page. |
| `scripts/` | Setup scripts, `init_private.py`, and the mock-portal demo. |
| `tests/` | Unit, security, integration and end-to-end tests, plus the mock ATS portals. |
| `private/` | Created on first run, gitignored: your resume, profile, database, browser profile, generated PDFs. |
| `web/config/base_resume.example.json` | Template for your base resume. |
| `web/fonts/` | Carlito fonts used to build the tailored resume PDF ([SIL Open Font License](web/fonts/OFL.txt)). |
| `data/` | Snapshot of the original tracker, the company scoring sheet, and the MCP collector's raw/classified job listings. |
| `docs/` | Final company list, collector status by company, and the first manual check report. |

## Collector setup

1. Your base resume (same shape as `web/config/base_resume.example.json`) lives in `private/base_resume.json`
   (see Quick start). `private/`, `web/config/base_resume.json` and `*.pdf` are gitignored, so your phone, email
   and resume stay off GitHub.
2. For the Node browser scripts only: `npm install playwright && npx playwright install chromium`.

## Run the collector

```
python3 collector/collector.py --days 2                     # roles posted in the last 2 days, one JSON line each
python3 collector/collector.py --days 30 --company Colgate   # one company
python3 collector/collector.py --days 2 --status status.json # also write per-company status (blocked, counts)
python3 collector/collector.py check links.jsonl             # which saved apply links are dead
node collector/browser_check.js links.jsonl                  # same, through a real browser
node collector/workday_browser_search.js "Procter & Gamble"  # Workday sites that block the collector
```

Some Workday sites answer automated requests with a Cloudflare challenge (HTTP 429). The collector
reports those as blocked and moves on; it does not try to get around them.

## Update and view the feed

```
python3 collector/collector.py --days 30 > run.jsonl
python3 tools/build_feed_json.py run.jsonl
uvicorn backend.main:app --host 127.0.0.1 --port 8000      # open http://localhost:8000
```

(`cd web && python3 -m http.server 8000` still works for browsing the feed alone, without Auto Apply.)

`build_feed_json.py` keeps each role's first-seen date between runs. Fields the original feed filled
by judgment (specialty `areas`, `shortlist` chance, `why`, `gaps`, `experience`, `workMode`) are not
produced by the collector; add them to `jobs.json` by hand if you want them. Set `"status": "closed"`
on roles that close.

To run it on a schedule, add a cron job (or a GitHub Actions workflow) that runs the three commands above.

## MCP job radar artifact page

A second, independent pipeline builds a public, self-contained "Analytics Job Radar" page at
`web/artifact/index.html`, instead of scraping each company's own careers portal directly:

1. **`collector/mcp_collector.py`** reads the Mumbai-tagged rows of `data/company_scores.csv`
   (any row whose `primary_city` or `cities` mentions Mumbai) and, for each company, asks
   [Job Seek](https://jseek.co/mcp) (primary) whether it has matching Mumbai postings for that
   company; if not, it falls back to [freehire.me](https://freehire.me/api/v1)'s keyless public
   API (`GET /companies`, `GET /jobs/search?company_slug=...&cities=Mumbai`). Company-name
   variants in parentheses/ampersands (e.g. `"Zomato & Blinkit (Eternal)"`) are expanded into
   plain aliases before lookup. Postings are kept only if first seen/posted in the last 7 days
   (`--days` adjustable in the script), and a posting already attributed to one company in the
   run is never attached to a second one. Output: `data/job_listings_data_raw.csv` and a run log
   at `data/job_listings_collector_run.log`.
2. **`tools/classify_jobs.py`** reads that raw CSV, classifies each opening's title/description
   into `Data Analyst`, `Business Analyst` or `Data Scientist` (or drops it as out of scope),
   scores it against Meet's resume skills, and writes the final `data/job_listings_data.csv`.
3. **`tools/build_artifact.py`** embeds that CSV as JSON into `web/artifact/template.html` and
   writes `web/artifact/index.html` — a single, dependency-free file with multi-select filters
   (company, role type, location, source), a minimum-match-score slider, search, sorting, a
   JD viewer and browser-local application tracking. Being self-contained, it also works if
   copied out and pasted into Claude/ChatGPT as a canvas, not only when hosted.

Run all three from the repository root, in order (`pip install -r requirements-mcp-collector.txt`
first; `classify_jobs.py` and `build_artifact.py` use only the standard library):

```
pip install -r requirements-mcp-collector.txt
python collector/mcp_collector.py
python tools/classify_jobs.py
python tools/build_artifact.py
```

`.github/workflows/pages.yml` redeploys `web/artifact/` to GitHub Pages on every push that
touches it; enable Pages once for the repo (Settings → Pages → Source: GitHub Actions).

## Hosting the page

Static hosts can serve the contents of `web/` for feed browsing. On GitHub Pages, use a GitHub Actions
deployment that uploads `web/` as the Pages artifact, with the feed data you intend to share. Keep any
personal resume JSON out of the artifact. Run the Auto Apply app locally.

The page has two modes:

- **On claude.ai** (as a Claude artifact) it reads roles from the artifact's database and uses Claude
  for the "Tailor resume" button.
- **Self-hosted with the local app** (`uvicorn ...`) it reads the feed through the app and adds the Auto Apply,
  Tracker, Profile and Answers tabs; tailoring runs in the backend (deterministic, plus your LLM if configured).
- **Plain static hosting** (`python3 -m http.server`, GitHub Pages) it reads `data/jobs.json` and
  `data/meta.json`; browsing, filtering and the PDF builder work, Auto Apply does not.

## Customizing

- Companies: `collector/ats_config.json`.
- Cities and title keywords: `CITY_TERMS` and the title rules near the top of `collector/collector.py`.
- Specialty-area tags and city filters on the page: `AREAS` and `CITIES` in `web/index.html`.
- Tailored PDF file name: built from the `name` in your base resume, as `<YourName>_<Company>_<DA|BA|DS>.pdf`.
- Form question categories and their sensitivity: `CATEGORY_RULES` in `backend/services/normalize.py`.
- Skills the tailor knows and their domains: `backend/services/skills_lexicon.py`.
- Portal behaviour: `backend/browser/adapters/<ats>.py`. Safety limits: `.env` (see `.env.example`).
