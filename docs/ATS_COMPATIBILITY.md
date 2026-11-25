# ATS compatibility

Last updated 2026-11-25. **No adapter has been run against a live career site yet.** The build environment could
not reach real portals, and real submissions were out of bounds. "Mock-tested" means the full workflow (open,
sign-in pause, fill, multi-page navigation, review, approval, guarded submit, confirmation) passed against a local
page that imitates the platform's public markup (`tests/fixtures/mock_ats/`). Real sites differ in details, change
without notice and may block automation, so expect to fix selectors the first time each platform is used for real.

Unsupported or unfamiliar pages fail safe: the app fills the fields it recognises, then hands over in **assisted
mode** with the browser open. It never claims a submission it can't confirm.

| ATS | Adapter | Support level shown | Mock-tested | Live-tested | Companies in your feed | Notes |
|---|---|---|---|---|---|---|
| Workday | `workday.py` | full | yes (multi-page, sign-in, Add work/education panels, comboboxes, conditional question, declaration) | no | 30 | Needs a portal account per company; you sign in once in the app's browser. Some tenants sit behind Cloudflare and may show a challenge. |
| Greenhouse | `greenhouse.py` | full | yes (single page, select, sensitive optional skipped, consent declaration, silent portal → unverified) | no | 2 | Hosted (`boards.greenhouse.io`, `job-boards.greenhouse.io`) and embedded forms. |
| Lever | `lever.py` | full | yes (posting → /apply, radio, experience bands, thanks page) | no | 3 | |
| Ashby | `ashby.py` | partial | no | no | 0 | React form; built from public markup only. |
| SmartRecruiters | `smartrecruiters.py` | partial | no | no | 4 | Multi-step "oneclick-ui"; screening questions vary. |
| Oracle HCM (Recruiting Cloud) | `oracle_hcm.py` | partial | no | no | 4 | Email + one-time-code sign-in: you enter the code yourself. |
| SAP SuccessFactors | `successfactors.py` | partial | no | no | 4 | Account required; old and new UIs differ. |
| iCIMS | `icims.py` | partial | no | no | 1 | Forms run inside an iframe; account usually required. |
| Eightfold | `eightfold.py` | partial | no | no | 3 | Often redirects to the company's underlying ATS. |
| Other / company sites | `generic.py` | assisted | yes (unknown page → assisted mode) | no | 61 | Amazon, Radancy, Paradox, Bank of America and custom portals use the generic adapter plus the optional AI planner. |

Counts come from `collector/ats_config.json` (112 companies; `GET /api/ats-distribution` shows the same).

## What each level means in the app

- **full**: adapter for the platform's known structure, mock-tested end to end. Forms are filled automatically up
  to the review page.
- **partial**: adapter written from the platform's public page structure, not yet run end to end. Known steps
  are filled; anything unfamiliar is handed to you.
- **assisted**: no adapter. The official page opens, recognised fields are filled, you finish the rest.

In every case you sign in, solve CAPTCHAs, confirm declarations and approve the final submission yourself.

## Trying a platform for real the first time

1. Pick a job you actually want, on a platform you already have an account for.
2. Start Auto Apply and watch the browser window. Stop at the review page if anything looks wrong.
3. If a field is missed or misread, note the label and the portal, then fix the adapter's mapping in
   `backend/browser/adapters/<ats>.py` (or add a category rule in `backend/services/normalize.py`). Saving a mock
   copy of the page into `tests/fixtures/mock_ats/` and adding a scenario to `ground_truth.json` keeps it fixed.
4. Update the "Live-tested" column above with the date.
