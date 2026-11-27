# Career portal coverage V2

PR #11 adds PhonePe's official job snapshot, shared JobPosting parsing, bounded collection windows, earlier detection of incomplete pagination, and a read-only audit command. Previously collected jobs remain in the GCS feed during collection errors. The feed applies explicit official detail closures only from successful sources and can reopen those jobs when later confirmed active. Listings with a temporary detail failure retain a pending flag and carry a null date when no official date is available. Refreshes use the object generations observed before collection to reject writes that would overwrite newer data. Jobs and metadata are two separate GCS objects, so a publication interrupted between uploads can leave metadata one generation behind.

## Live observations on 27 November 2026

The [machine-readable report](portal_validation.json) contains one row per enabled company. Seven disabled expansion companies are listed separately. Null indicates that the value could not be established. The listing counts reflect each adapter's query scope and the elapsed time of the run. For example, Workday stops when it reaches older listings, and some other adapters return global results. Target-location counts use the existing dashboard city and remote criteria.

| Observation | Earlier audit | Candidate audit |
| --- | ---: | ---: |
| Enabled registry entries | 112 | 112 |
| Sources that returned listings without collector errors | 28 | 38 |
| Empty sources | 1 | 1 |
| Partial sources | 0 | 2 |
| Blocked sources | 16 | 19 |
| Failed sources | 1 | 1 |
| Skipped sources | 14 | 0 |
| Unconfigured sources | 52 | 51 |
| Source listings observed | 5,013 | 6,337 |
| Relevant listings emitted | 156 | 175 |
| Emitted listings with description text | 156 | 175 |

Both audits ran from the same environment with four workers and a seven-day window. The first ran on in-progress code with a 150-second budget for starting companies and the default challenge wait budget. The candidate ran the collector at `fa07c5e` with a 300-second budget and challenge waits disabled. The figures describe both runs. A controlled comparison against `main` under identical execution budgets remains pending.

- **PhonePe.** The official openings page loads the snapshot from PhonePe's domain. The run extracted 145 public listings, including 119 target-location candidates and one seven-day role with description text. A sampled detail page confirmed the SmartRecruiters tenant and exposed the original posting date. The snapshot returned 1,000 rows including nonpublic records, so the public result is reported as partial pending evidence of completeness. [Openings](https://www.phonepe.com/careers/job-openings/) · [Public snapshot](https://www.phonepe.com/apollo/job-postings/latest.json) · [Sample detail](https://jobs.smartrecruiters.com/PHONEPELIMITED/1000000000006240-lead-analyst-credit-risk-management)
- **HDFC Bank, Axis Bank, Nykaa, Flipkart, and Urban Company.** The report records official career pages. HDFC Bank links to its RippleHire tenant. Flipkart's robots URL redirected to the home page during inspection. These sources still need a verified, permitted listing method and completeness checks. [HDFC Bank](https://www.hdfc.bank.in/careers) · [Axis Bank](https://www.axis.bank.in/careers) · [Nykaa](https://careers.nykaa.com/) · [Flipkart](https://www.flipkartcareers.com/jobslist) · [Urban Company](https://careers.urbancompany.com/)
- **Candidate errors.** Deutsche Bank's Workday listing endpoint returned HTTP 400. Hindustan Unilever returned a detail page without JobPosting structured data. The report records blocked paths for shared SmartRecruiters and Eightfold hosts and older SuccessFactors paths. Those integrations need permitted alternatives. Robots and redirect enforcement also requires a staging comparison with the existing production run.

## Reproduce the audit

```bash
COLLECT_CHALLENGE_BUDGET_SECONDS=0 python -m tools.audit_portals \
  --days 7 --workers 4 --deadline 300 --output /tmp/portal-audit.json
```

The collector CLI and audit check robots rules before HTTPS requests, honor crawl delays, and stop at redirects for review. The audit leaves Cloud Storage and the dashboard untouched. Use an independent listing sample to measure recall and verify portal ownership, application URLs, complete descriptions, and pagination. The audit's raw duplicate counter measures repeated company and requisition IDs in emitted rows. Published-feed duplicate verification remains separate.

The browser probe is for discovery. Chromium passed a local Playwright fixture covering JavaScript rendering and redirect containment. The checksum-verified non-stealth Obscura v0.2.7 build connected over CDP and executed JavaScript in an intercepted fixture. Obscura failed navigation in the loopback network fixture. Its production use remains gated on a passing redirect-containment test in a representative environment. The local test used Playwright 1.65.2. GitHub metadata reported Apache-2.0 for Playwright and Obscura and MIT for Job Seek and datascry/OpenRoles. Job Seek and OpenRoles are reusable references for source handling. The collector uses its existing adapters and imports no code from those projects. [Obscura release](https://github.com/h4ckf0r0day/obscura/releases/tag/v0.2.7) · [Playwright](https://github.com/microsoft/playwright) · [Job Seek](https://github.com/colophon-group/jobseek) · [OpenRoles](https://github.com/datascry/openroles)

## Merge readiness

**Keep PR #11 in draft.** Current results cover the registry inventory and a live attempt for configured sources. The 112 independent portal audits, 95% accessible-source coverage and sampled recall, published duplicate and official-link targets, hourly freshness, and non-regression against production remain open. The collector uses its existing persistent feed and retains missing jobs. Absence-based expiration from complete source scans, recurring rediscovery, and browser extraction in the production image still need implementation or validation.

The production metadata object returned HTTP 403 from this environment, which has no configured GCP identity. Validate the Cloud Run job, scheduler, dashboard, feed generations, and authorized semantic JD review in isolation before requesting approval. See [Cloud Run staging and rollback](CLOUD_RUN.md#staging-and-rollback-for-collector-changes).
