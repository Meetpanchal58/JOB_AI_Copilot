# Security and safeguards

This app fills job applications with your personal data, in a real browser, on sites it does not control. The
design goal is that nothing is ever submitted without you, nothing private leaks, and anything uncertain stops
and asks.

## Human approval is mandatory, in code

There is no setting, environment variable or API flag that skips approval. Submission works like this:

1. The workflow reaches the portal's review page and builds a **snapshot**: every answer, the resume file's
   SHA-256, the destination domain and the declarations. Its SHA-256 is the snapshot hash.
2. The page shows you the review. When you press **Approve and submit**, `POST /approve` checks that the hash
   you saw is still the current one and that you ticked every required declaration, then issues a random
   single-use token stored in `approval_records`. Any newer approval supersedes older ones.
3. `POST /submit` resumes the paused workflow with that token. `SubmissionGuard` (`backend/browser/submission_guard.py`),
   the only code that can click a submit control, then checks independently:
   - the token exists for this application, unused and not invalidated;
   - the application is not already submitted, and no earlier submit attempt is recorded;
   - the snapshot rebuilt from the current state hashes to what you approved;
   - every value on the live page still matches the approved answers (a mismatch invalidates the approval);
   - the resume file on disk still has the approved hash, under `private/generated_resumes/`;
   - the page is on the approved domain and allowed by the URL policy;
   - the portal shows no validation errors;
   - exactly one submit control is present.
   It ticks only the declarations you confirmed, records the submit attempt, consumes the token, clicks once,
   then waits up to `SUBMIT_CONFIRM_SECONDS` for a real confirmation (message or reference number).
4. No confirmation means `SUBMISSION_UNVERIFIED`, which is never retried automatically: you check the portal or
   your email. Only a certain rejection (same form, same URL, visible errors) clears the attempt so you can fix
   and approve again. If the app stops while submitting, the application becomes `SUBMISSION_UNVERIFIED` on
   restart.

Everywhere else, `RestrictedExecutor` refuses to click anything whose text looks like submit / apply / send /
finish / confirm, so no adapter bug or LLM plan can submit.

## Declarations, credentials and sensitive questions

- Legal declarations (certify, consent, terms, privacy policy, e-signature, background check authorisation) are
  never ticked automatically. You confirm each one by its exact wording; only those are ticked, and only by the
  guard or after your explicit confirmation on an inner page.
- Password, OTP and verification-code fields are never filled. You sign in yourself in the visible browser
  window; the session persists in `private/browser_profile/`. CAPTCHAs are never solved; the workflow pauses.
- Sensitive questions (gender, ethnicity, disability, veteran status, religion, marital status, date of birth,
  nationality, national ID, criminal record) are answered only from answers you saved on your profile, flagged
  for review, and skipped when optional and unsaved. They are never inferred and never sent to the LLM.
- Volatile answers (CTC, notice period, start date) expire from answer memory after 30 days and are flagged when
  your profile value is old.

## URL policy and navigation

`backend/security/url_policy.py`: apply links must be `https`, carry no credentials, and resolve to the company's
known careers host or a known ATS platform domain (`PLATFORM_DOMAINS`, plus `EXTRA_ALLOWED_HOSTS`). Private,
loopback and link-local addresses are refused (SSRF). The browser route guard aborts navigation to any other
host while the workflow drives the page; it is relaxed only while you sign in yourself. Plain `http://127.0.0.1`
is accepted only when `ALLOW_LOCAL_TEST_PORTALS=true`, which the tests and the demo set and you should not.

## LLM safety

- The LLM never acts directly. Its outputs are JSON validated against Pydantic schemas, then checked again:
  job keywords must quote the job description, answers must match the field's options, categories must be
  known, browser plans may only use allowed actions on refs that exist on the page.
- When matching a yes/no paraphrase, the LLM receives eligible question labels and IDs. Answer values stay
  local. The matcher excludes sensitive, changing, expired and out-of-scope records and flags reused answers
  for review.
- The browser planner receives field references and whether a verified answer exists. The executor resolves
  values locally, including the checked state for routine checkboxes.
- No LLM-generated JavaScript, CSS selectors or shell commands are executed, ever.
- Page text and job descriptions are passed as delimited untrusted data with an instruction to ignore any
  instructions inside them (prompt injection). Even a fully compromised model can only propose fills and
  navigation clicks, which still go through the restricted executor and your review.
- The profile context for drafted answers excludes contact information, work authorization and compensation.
  The profile toggle (`allow_llm_processing`) disables the workflow's LLM features. Calls and tokens are
  budgeted per application.

## Local-only server

- `APP_HOST` must be a loopback address; the settings refuse anything else.
- `LocalOnlyMiddleware` rejects requests whose `Host` header is not localhost (DNS rebinding), requires a
  per-launch random `X-MRF-Token` and a same-origin `Origin` on every unsafe `/api/` request (CSRF), and sets
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `X-Frame-Options: DENY`.
- Static serving (`SafeStaticFiles`) is an allowlist: `index.html`, `assets/*.js|css`, fonts, `data/jobs.json`,
  `data/meta.json` and the example resume. `private/`, `.env`, the database, backend code and anything else
  return 404. Job ids in paths are validated.
- Out of scope: other software running as you on the same machine can read `private/` and call the local API.

## Secrets and personal data

- API keys come from the environment / `.env` (gitignored) or the OS keyring (service `meet-role-feed`, user
  `llm`; store with `python scripts/init_private.py --store-api-key`). None are in source code.
- Personal files live only in `private/` (gitignored): base resume, profile, database, checkpoints, browser
  profile, generated resumes, screenshots. Profile files are written atomically with mode 600 where the OS
  supports it.
- The legacy `web/config/base_resume.json` from the static page is moved into `private/` on first run.
- Logs and stored progress events pass through a redaction filter (emails, phone numbers, API-key-like strings).
- `.gitignore` covers every private path, `.env`, databases, PDFs, browser profiles and logs. The delivered zip
  was checked to contain no personal data. This folder was not a git repository when delivered, so there were no
  tracked private files to remove; before your first commit run `git status` and confirm nothing under
  `private/` or `web/config/base_resume.json` is staged.

## Limits per application

`MAX_BROWSER_ACTIONS=100`, `MAX_LLM_CALLS=20`, `MAX_LLM_TOKENS=60000`, `MAX_RETRIES=3`, `MAX_WORKFLOW_STEPS=150`,
`MAX_WORKFLOW_SECONDS=1800`, one active application at a time, duplicate applications blocked by company +
requisition id or canonical URL.

## Tests that cover this

`tests/security/` (executor refusals, uploads, URL policy, API host/origin/token checks, static allowlist),
`tests/e2e/test_mock_portals.py` (forged token, unconfirmed declaration, change after approval, no false
confirmation, CAPTCHA, single use, duplicates) and `tools/evaluate_agent.py`.
