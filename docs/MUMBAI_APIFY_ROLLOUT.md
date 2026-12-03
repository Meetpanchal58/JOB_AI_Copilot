# Mumbai registry and Workday fallback — draft rollout

2026-12-03: 143 was a candidate watchlist, not a validated count. Original registry: 158, 127 enabled, 31 disabled. This draft adds six evidence-backed candidates and disables 14 previously enabled entries with non-Mumbai configured locations pending local hiring evidence. Result: 164 registry records, 119 enabled (including Etraveli, currently unconfigured). Disabled records are retained for audit, not routine collection.

## New evidence
- Priceline: https://priceline.wd1.myworkdayjobs.com/en-US/Priceline/job/Analyst--Mobility-Products_R5892
- Russell Investments: https://russell.wd5.myworkdayjobs.com/russellinvestments/job/Mumbai/Analyst--Performance---Reporting_R-04298
- YouGov: https://yougov.wd103.myworkdayjobs.com/YouGov_External_Careers/job/Mumbai-India/Senior-Data-Analyst_JR1093
- Nielsen: https://jobs.smartrecruiters.com/TheNielsenCompany/3743990014453946-senior-data-analyst-i-survey-programming
- PayU: https://careers.payu.in/PayU/go/_/514880/?location=Mumbai
- Etraveli: https://etraveligroup.teamtailor.com/jobs/8483961-data-analyst-i

These public employer pages establish relevant hiring evidence; no live collector validation was performed. Existing verified flags retain their prior scope. Remaining proposed additions (Purplle, Circana, Epsilon, Macquarie, Bloomberg, BookMyShow, Bain, Cargill, Bayer, Sanofi, Beiersdorf, Worldline, Netflix) and existing reconsideration candidates require individual official Mumbai office/role evidence and listing validation. HighLevel is excluded pending Mumbai evidence. Atlassian and Axis Max Life require review. A zero current vacancy count is not a reason to exclude an otherwise eligible company.

## Fallback
Use the independent index documented at https://apify.com/mobiusengine/workday-jobs-api only for blocked or partial Workday primary sources on full refresh. No direct employer restrictions are circumvented by changing request mechanics. Confirm provider terms/data rights before activation. Set APIFY_TOKEN via secret manager and APIFY_WORKDAY_FALLBACK=1; default disabled. APIFY_WORKDAY_MAX_COMPANIES defaults to 5, capped at 25. Each request limits results to 100 and requests a USD 0.02 charge cap. No profile or resume data sent. Index listings are not independently live-verified and have no full descriptions. Never infer closures or successful coverage from this source.

## Before merge
- Run collector and feed regression tests; add mocked API/normalization tests, including malicious URLs, off-city results, partial/blocked states and duplicates.
- Verify canonical requisition identity across sources and that downstream feed preserves provenance and pending detail; do not use incomplete descriptions for tailoring or auto-apply.
- Test actual actor with an approved token and verify exact company coverage, date freshness, charge cap and result schema.
- Persist a daily fallback cache/cooldown across Cloud Run executions and batch company requests; current prototype is full-refresh-only, not guaranteed once daily.
- Audit all candidate employers, including old disabled entries; record portal, employer identity, Mumbai role or operational evidence, ATS, robots policy, listing and detail checks, exact blockers.
- Validate Mumbai filtering across feed, API and frontend; preserve historical applications.
- Run CI and live smoke tests before deployment. No paid API run or production changes performed.
