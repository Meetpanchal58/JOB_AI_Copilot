# Architecture

Meet Role Feed 2.0 is a local-first app: one FastAPI process on `127.0.0.1`, a SQLite database, a persistent
Chromium profile and the existing static feed page. Nothing is hosted; personal data never leaves your machine
except the redacted text you choose to send to your own LLM endpoint.

```
 web/index.html  (feed + resume panel, unchanged look)
   └─ web/assets/auto_apply.js, application_tracker.js, profile_settings.js
        │  fetch + SSE, per-launch X-MRF-Token header
        ▼
 backend/main.py  FastAPI on 127.0.0.1  ── LocalOnlyMiddleware (Host/Origin/token), SafeStaticFiles (allowlist)
   ├─ api/          jobs · profile · resumes · applications · answer memory
   ├─ services/     application_runner (one LangGraph thread per application), applicant_profile, answer_memory,
   │                resume_service + resume_generator (ReportLab), normalize, skills_lexicon, jobs, event_stream
   ├─ agents/       graph (LangGraph workflow), job_analyzer, resume_tailor, answer_resolver, validator, prompts
   ├─ browser/      manager (persistent Chromium), form_inspector, action_executor (restricted), ats_detector,
   │                adapters/ (one per ATS), submission_guard (the only code that clicks Submit), ai_fallback
   ├─ llm/          provider (OpenAI-compatible, JSON + Pydantic validation, budgets, usage), schemas
   ├─ security/     url_policy, redact, secrets (env → OS keyring), local_guard
   └─ database/     SQLAlchemy models, repositories, Alembic migrations (migrations/)
 private/ (gitignored)   base_resume.json · applicant_profile.json · applications.db · checkpoints/graph.db
                         · browser_profile/ · generated_resumes/ · screenshots/
```

The collector (`collector/`) and `tools/build_feed_json.py` are unchanged and still produce `web/data/jobs.json`.
The app reads that file (`JOBS_FILE`) and `collector/ats_config.json` to know each company's portal.

## Workflow

Each application is a LangGraph `StateGraph` thread checkpointed to `private/checkpoints/graph.db`
(`AsyncSqliteSaver`). Pauses use `interrupt()`; your answer resumes them with `Command(resume=...)`, so a paused
application survives an app restart. Browser objects are never stored in graph state: the state holds a browser
session id, and if that page is gone after a restart the workflow reopens the portal and re-inspects.

```
start_check → analyze → profile → tailor → open_browser → auth ─┬─ wait_login (you sign in / solve CAPTCHA)
                                                                └─ inspect → resolve ─┬─ ask (missing answers,
                                                                                      │       declarations)
                                                                                      └─ fill → validate → route_page
 route_page ─┬─ next page → inspect …
             ├─ unknown page → ai_fallback (if enabled) → inspect, or assist (you finish in the browser)
             └─ review page → review → approval ─┬─ submit (SubmissionGuard) → finish
                                                 ├─ edit answers / swap resume / re-check → back to the form
                                                 └─ cancel
```

Every node runs inside a wrapper that enforces cancellation, `MAX_WORKFLOW_STEPS`, `MAX_WORKFLOW_SECONDS`, turns a
blocked URL into a pause, and turns any other error into `FAILED` with a screenshot. Statuses:
`NOT_STARTED, PREPARING, OPENING_BROWSER, WAITING_FOR_LOGIN, FILLING_FORM, WAITING_FOR_USER, VALIDATING,
READY_FOR_REVIEW, APPROVED, SUBMITTING, SUBMITTED, SUBMISSION_UNVERIFIED, FAILED, CANCELLED, ALREADY_APPLIED,
JOB_CLOSED`. On restart, an application that was `SUBMITTING` becomes `SUBMISSION_UNVERIFIED` (never retried).

Progress events are stored (redacted) in `application_events` and streamed to the page over SSE
(`GET /api/applications/{id}/events`).

## Deterministic first, LLM second

1. **Form inspection** (`form_inspector.py`) runs one fixed script in the page that tags each visible control with
   `data-mrf-ref`, reads its label (label/for, aria-labelledby, aria-label, legends, Workday automation ids),
   required flag, options, current value, section and group. Honeypots and hidden controls are skipped. These refs
   are the only locators actions can use.
2. **Classification** (`normalize.classify`) maps labels to ~60 categories with a fixed keyword table and a
   sensitivity: `credential`, `declaration`, `sensitive`, `volatile`, `normal`. Only labels it can't place go to
   the LLM classifier, whose answer must be one of the known categories.
3. **Answer resolution** (`answer_resolver.py`), in order: your explicit answer → applicant profile → repeating
   sections (work/education entries) → resume → answer memory → value the portal pre-filled (flagged) → LLM
   proposal (validated against options, always flagged for review) → ask you. Sensitive questions are answered only
   from answers you saved, and optional ones are skipped. Volatile values (CTC, notice period) come from the
   profile and are flagged when old. Declarations and credentials are never answered.
4. **Normalization** puts values in the form's format: phone with or without country code, dates, CTC in rupees /
   lakhs / monthly, experience bands read half-open so 2.5 years never becomes "3-5", options matched exactly or
   not at all.
5. **ATS adapters** know each platform's entry button, page structure, review page and confirmation markers.
   Unknown pages fall back to the generic adapter, then optionally to the AI planner, then to assisted mode.

## LLM layer

`llm/provider.py` talks to any OpenAI-compatible endpoint in JSON mode and validates every reply against a
Pydantic schema (`llm/schemas.py`), with one repair attempt. Each call is counted against per-application
budgets (`MAX_LLM_CALLS`, `MAX_LLM_TOKENS`) and logged in `llm_usage` with tokens and estimated cost. Prompts
are versioned in `agents/prompts.py`; page text and job descriptions are wrapped as untrusted data and the
model is told to ignore instructions inside them. The profile sent to the model (`redacted_profile_for_llm`)
has no name, contact details or compensation. With no LLM configured everything still works: unknown questions
are asked to you and tailoring uses the deterministic lexicon.

Uses: job analysis (keywords must quote the JD), field classification, answer proposals, Technical Skills
re-ordering, and the browser fallback planner.

## Resume tailoring

`resume_tailor.py` changes only the Technical Skills section. JD keywords come from `job_analyzer.py`
(required vs preferred, by section and sentence). A skill is added only when the rest of your resume (projects,
experience, education, summary) shows it, or it's in `approved_extra_skills` on your profile. Skills outside the
role family's domains can be removed, except a never-remove list (Python, SQL). `validate_preservation` rejects
any result where anything outside Technical Skills differs from the base resume. The report lists added,
removed, re-ordered and unsupported keywords. PDFs are rendered by ReportLab (`resume_generator.py`, A4, the same
layout and Carlito fonts as the page's PDF builder) into `private/generated_resumes/` and named
`<NamePrefix>_<CompanyShort>_<DA|BA|DS>.pdf`. Each version is stored with its SHA-256; uploads must match it.

## Browser layer

`browser/manager.py` keeps one persistent Chromium context (`private/browser_profile/`) so your portal sign-ins
persist. A route guard aborts navigation to hosts outside the job's allowed domains (switched off only while you
sign in yourself, because SSO uses other domains). `action_executor.RestrictedExecutor` is the only way the
workflow touches a page: fill, select, radio, checkbox, combobox, upload, navigation clicks, scroll, wait. It
refuses submit-like buttons, declarations (unless privileged by your confirmation), credential fields, uploads
outside `private/generated_resumes/` or with the wrong hash, and anything past `MAX_BROWSER_ACTIONS`.

`browser/ai_fallback.py` gives the LLM page metadata (labels, types, options; never values) and accepts back a
JSON plan of allowed actions, each checked against the page's refs before it runs through the same executor.
No generated JavaScript, selectors or shell commands are ever executed. **Browser Use is not installed or used**;
`requirements-ai.txt` lists it for anyone who wants to experiment with it as a planner behind the same executor.

## Submission

`browser/submission_guard.py` is the only code path that clicks a submit control. See [SECURITY.md](SECURITY.md).

## Data model

SQLite (WAL, foreign keys) via SQLAlchemy, schema managed by Alembic (`migrations/versions/0001_initial_schema.py`):
`applications` (status, dedupe key, thread id, submit attempt, confirmation ref, outcome), `application_answers`,
`answer_memory`, `application_events`, `approval_records` (single-use tokens bound to a snapshot hash),
`resume_versions`, `llm_usage`, `job_analysis_cache`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/session` | status; the per-launch token the page sends on unsafe requests |
| GET | `/api/jobs`, `/api/feed/jobs`, `/api/feed/meta`, `/api/ats-distribution` | feed with ATS support level and application status |
| GET/PUT | `/api/profile` | applicant profile |
| POST | `/api/resumes/tailor` · GET `/api/resumes/{id}`, `/{id}/file` | tailored resume and its PDF |
| POST | `/api/applications/start` | start Auto Apply for a job |
| GET | `/api/applications`, `/{id}`, `/{id}/events` (SSE), `/{id}/events/list`, `/{id}/review` | state and progress |
| POST | `/{id}/answer`, `/{id}/resume`, `/{id}/recheck`, `/{id}/cancel` | your input while paused |
| POST | `/{id}/approve` then `/{id}/submit` | approval token bound to the review snapshot, then the guarded submit |
| PUT | `/{id}/outcome` | record interview / rejection / offer |
| GET/POST/PUT/DELETE | `/api/answer-memory` | saved answers |
