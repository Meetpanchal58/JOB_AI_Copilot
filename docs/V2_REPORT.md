# Meet Role Feed 2.0: implementation report (2026-11-25)

## Summary

The repository now contains a local FastAPI app that runs the flow job discovery → job analysis → Technical Skills
tailoring → Auto Apply → your review → approved submission → tracking. The existing collector, feed page and
resume panel still work as before. The app runs end to end against local mock portals. **It has not been run on
any live career site.**

## Files

**Created**
- `backend/`, 64 Python modules:
  - `config.py`, `main.py`
  - `api/`: jobs, profiles, resumes, applications, answer_memory
  - `agents/`: graph, state, job_analyzer, resume_tailor, answer_resolver, validator, prompts
  - `browser/`:
    - manager, form_inspector, action_executor, ats_detector, submission_guard, ai_fallback
    - `adapters/`: base, workday, greenhouse, lever, ashby, smartrecruiters, oracle_hcm, successfactors, icims, eightfold, generic, registry
  - `database/`: models, connection, repositories
  - `llm/`: provider, schemas
  - `schemas/`: profile, forms, api
  - `security/`: url_policy, redact, secrets, local_guard
  - `services/`: application_runner, applicant_profile, answer_memory, duplicate_detector, event_stream, jobs, normalize, resume_generator, resume_service, skills_lexicon
- `migrations/` (Alembic env and the initial schema), `alembic.ini`
- `web/assets/`: auto_apply.js, auto_apply.css, application_tracker.js, profile_settings.js
- `tools/evaluate_agent.py`
- `scripts/`: setup.sh, setup.ps1, init_private.py, demo_mock_portals.py
- `tests/`:
  - unit (6 files), security (2), integration (1), e2e (2)
  - `fixtures/test_resume.json` (synthetic)
  - `fixtures/mock_ats/`: a server and 9 mock pages, plus ground_truth.json
- `requirements.txt`, `requirements-dev.txt`, `requirements-ai.txt`, `.env.example`, `pyproject.toml`
- Docs: `docs/ARCHITECTURE.md`, `SECURITY.md`, `ATS_COMPATIBILITY.md`, `EVALUATION.md`, `evaluation/latest_mock_results.json`, this report

**Modified**
- `web/index.html`. The edits are small:
  - It links the new CSS and scripts.
  - It adds a hook on each job row for the Auto Apply button.
  - When it is served by the app, it reads the feed and your resume through the app.
- `.gitignore` now covers private/, .env, databases, PDFs, browser profiles, logs and caches.
- `README.md` has new setup, usage, testing and docs sections. The collector instructions are kept.

**Unchanged**: `collector/`, `tools/build_feed_json.py`, `web/fonts/`, `data/`, and the earlier docs.

## Features

- **Auto Apply** opens the official apply page in a visible persistent Chromium window and detects the ATS.
  - When the portal needs a sign-in, an email code or a CAPTCHA, it pauses so you can handle it.
  - It fills every page from your profile, resume, repeated work and education sections, and saved answers.
  - It uploads the resume, handles multi-page forms and conditional questions, and stops at the review page.
- **Live progress** streams over SSE. Paused applications survive an app restart because they are saved in LangGraph checkpoints.
- **Missing answers and declarations** come to you as a short form. Answers you choose to remember go into answer memory, which you can edit on the Answers tab.
- **Review** shows each answer with its source and flags, plus warnings, a resume preview, the keyword change report and the exact wording of each declaration.
  - From the review you can edit answers, swap the resume, re-check the page or cancel.
- **Approved submission** works through a single-use token tied to the snapshot of what you reviewed (see SECURITY.md).
  - It reports Submitted only when the portal shows a confirmation, and Unverified otherwise.
- **Tailoring** changes the Technical Skills section only, based on evidence in your resume. The Tailor tab does this locally when the page is served by the app.
  - Each tailored resume becomes a ReportLab PDF named `<Name>_<Company>_<DA|BA|DS>.pdf`, with a report of added, removed and unsupported keywords.
- **Tracker** lists every application with its status and events, and lets you record interviews, rejections and offers.
- The **Profile** tab holds CTC, notice period, work authorisation, preferences, approved extra skills and saved sensitive answers.
- **LLM support** is optional and works with any OpenAI-compatible endpoint, local models included.
  - Every output is validated and budgeted, and the cost is tracked.
  - The app works without an LLM.
- **ATS adapters**: Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Oracle HCM, SuccessFactors, iCIMS, Eightfold, plus a generic adapter. Pages no adapter recognises go to an assisted mode.

## ATS platforms tested

| ATS | Mock portal, full workflow | Live site |
|---|---|---|
| Workday | yes | no |
| Greenhouse | yes | no |
| Lever | yes | no |
| Generic (unknown page into assisted mode) | yes | no |
| Ashby, SmartRecruiters, Oracle HCM, SuccessFactors, iCIMS, Eightfold | no (adapters written, untested) | no |

## Test and evaluation results

- `pytest`: 53 passed. That is 35 unit tests, 9 security and integration tests, and 9 end-to-end tests on mock portals.
- `ruff check`: clean. `mypy backend`: no issues in 64 files.
- `tools/evaluate_agent.py` on the mocks:
  - field F1 1.00, answer accuracy 1.00, completion 4/4
  - 1.0 interventions per application, 0 unauthorized submissions, 0 false confirmations
  - 25/25 safety checks, $0 LLM cost (no LLM configured)
  - The mocks were built alongside the adapters, so these numbers prove the safeguards hold. They do not prove the agent works on real sites.
- A fresh-copy setup was checked:
  - `init_private.py`, `alembic upgrade head` and `uvicorn` all ran.
  - `/api/health` answered.
  - `private/`, `.env` and backend files returned 404.
- The UI was clicked through in headless Chromium against the demo: Auto Apply → missing info → review → approve → Submitted.

## Safeguards

- Approval is mandatory in code. The approval token is single-use and bound to the snapshot hash.
- The approval is checked again against the live page and the resume hash before the click.
- Only one submit attempt is made, and it is never retried after an unclear result.
- Declarations are never ticked automatically.
- Password, OTP and CAPTCHA fields are never touched.
- Sensitive questions are answered only from answers you saved.
- The restricted executor refuses submit-like clicks and unapproved uploads.
- The URL policy applies an allowlist and blocks SSRF. A navigation guard keeps the browser on allowed sites.
- LLM output is never executed. Prompt-injection rules are in place, and the model gets a redacted profile.
- The server is localhost only. It checks Host, Origin and a per-launch token, and serves static files from an allowlist.
- Secrets are read from env or the keyring. Logs are redacted. All personal data stays in a gitignored private/.
- Limits apply to browser actions, LLM calls and tokens, workflow steps and time, and the number of concurrent applications.

## Limitations

- Nothing has been tested on a live ATS. Expect adapter fixes the first time each portal is used.
  - Real Workday tenants vary, and some sit behind Cloudflare.
  - iCIMS forms inside cross-origin iframes aren't inspected.
  - Oracle and SuccessFactors flows are written from public markup only.
- Browser Use is not installed. The AI fallback is a small JSON action planner that goes through the same executor.
- One application runs at a time, and the browser window must stay open while it does.
- Free-text questions like "Why do you want to join?" are drafted only when an LLM is configured, and you always review them. Without an LLM they are asked to you.
- Collector, feed and Auto Apply run on demand. Nothing is scheduled.
- No git history was created or changed. The folder was not a git repository.

## Start

```
bash scripts/setup.sh            # Windows: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
. .venv/bin/activate
python scripts/init_private.py --resume path/to/base_resume.json
uvicorn backend.main:app --host 127.0.0.1 --port 8000     # open http://localhost:8000
python scripts/demo_mock_portals.py                       # safe demo on mock portals, http://127.0.0.1:8001
```
