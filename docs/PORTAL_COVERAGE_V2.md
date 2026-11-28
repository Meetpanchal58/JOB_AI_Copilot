# Career portal coverage V2

## Follow-up validation on 28 November 2026

Four previously unconfigured sources now use validated existing adapters. The registry
contains **66 configured and 46 unconfigured** enabled companies, plus the unchanged
seven disabled expansion entries. Configuration is not a claim of successful collection.
[Isolated live evidence](source_validation_2026-11-28.json) records the following snapshots:

| Company | Source requisitions | Seven-day candidates | Candidates with descriptions | Seconds |
| --- | ---: | ---: | ---: | ---: |
| BNP Paribas | 432 | 77 | 77 | 339.8 |
| JioStar | 193 | 35 | 35 | 151.0 |
| Titan | 272 | 6 | 6 | 24.0 |
| IDFC FIRST Bank | 1,279 | 34 | 34 | 85.1 |

These 152 candidates are **not** 152 verified profile matches. Precision and recall
against labeled descriptions remain unmeasured. Counts change between live requests.
JioStar's initial 193-listing reference was traversed completely after fixing a
Workday bug: later pages report `total: 0` despite returning jobs. IDFC's final
reference contained 1,376 location rows and 1,279 unique requisitions. The previous
Phenom adapter silently stopped at 1,000 rows. Phenom now checks the advertised
row count, deduplicates requisitions and reports missing, repeated or capped pages
as incomplete rather than successful zero results.

BNP now has a 600-second source budget within the overall refresh deadline. Its
paced crawl completed without increasing request frequency. Official public job
detail pages are the feed links; the linked application ATS excludes crawling
and was not fetched. This does not certify the end-to-end application flow.

Collection no longer requires title keywords before reading job descriptions.
Undated official vacancies are retained with `postingDateUnknown`, without inventing
a posting date. A subsequent verified date clears that flag. The profile matcher
sends conflicting title/description cases for review rather than rejecting solely
by title. Some native adapters still use configured search terms, so global
95% recall is not established by this change.

Robots checks support bounded HTTPS canonical `www` redirects to `/robots.txt`.
Home/login redirects, unrelated hosts and HTML masquerading as a policy remain
errors. Discovery revalidates the public address of each policy redirect.

Keep PR #11 in draft. Full source coverage, labeled matching evaluation, production
browser fallback and authenticated Cloud Run staging remain outstanding. No merge
or production deployment was performed. The older comparison below is historical
and used title-filtered collection; its emitted counts are not comparable to the
new broader candidate counts.


PR #11 adds PhonePe's official job snapshot, shared JobPosting parsing, bounded collection windows, earlier detection of incomplete pagination, structured India-eligible remote matching, and a read-only audit command. Previously collected jobs remain in the GCS feed during collection errors. The feed applies explicit official detail closures only from successful sources and can reopen those jobs when later confirmed active. Listings with a temporary detail failure retain a pending flag and carry a null date when no official date is available. Refreshes use the object generations observed before collection to reject writes that would overwrite newer data. Jobs and metadata are two separate GCS objects, so a publication interrupted between uploads can leave metadata one generation behind.

## Live observations on 27 November 2026

The [machine-readable report](portal_validation.json) contains one row per enabled company. Seven disabled expansion companies are listed separately. Null indicates that the value could not be established. The listing counts reflect each adapter's query scope and the elapsed time of the run. For example, Workday stops when it reaches older listings, and some other adapters return global results. Target-location counts use the existing dashboard city and remote criteria.

| Observation | Main | Candidate |
| --- | ---: | ---: |
| Enabled registry entries | 112 | 112 |
| Sources that returned listings without collector errors | 39 | 38 |
| Empty sources | 1 | 1 |
| Partial sources | 0 | 2 |
| Blocked sources | 16 | 19 |
| Failed sources | 1 | 1 |
| Skipped sources | 3 | 0 |
| Unconfigured sources | 52 | 51 |
| Source listings observed | 6,195 | 6,333 |
| Relevant listings emitted | 174 | 176 |
| Emitted listings with description text | 174 | 175 |
| Repeated company and requisition pairs in emitted rows | 0 | 0 |

The `main` baseline (`8957a91`) and candidate (`ee20a6e`) ran consecutively from the same environment with four workers, the same seven-day date window, a 300-second budget, zero challenge waits, and the same robots checks. Main finished in 271.4 seconds and the candidate in 271.8 seconds. The candidate obtained one additional PhonePe role and retained one Hindustan Unilever role with a pending description. Hindustan Unilever moved from `ok` to `partial` because the collector now reports the missing detail record. Three employers sharing SmartRecruiters were skipped on main after the first path restriction. The candidate checked and reported each path independently.

The observed success count was 38 of 61 configured sources. Even counting the empty result, the current evidence falls short of 95% accessible-source coverage. This ratio uses configured sources as its denominator because access and extraction completeness have yet to be verified independently for all companies. Live portal changes can affect successive measurements.

- **PhonePe.** The official openings page loads the snapshot from PhonePe's domain. The run extracted 145 public listings, including 119 target-location candidates and one seven-day role with description text. A sampled detail page confirmed the SmartRecruiters tenant and exposed the original posting date. The snapshot returned 1,000 rows including nonpublic records, so the public result is reported as partial pending evidence of completeness. [Openings](https://www.phonepe.com/careers/job-openings/) · [Public snapshot](https://www.phonepe.com/apollo/job-postings/latest.json) · [Sample detail](https://jobs.smartrecruiters.com/PHONEPELIMITED/1000000000006240-lead-analyst-credit-risk-management)
- **HDFC Bank, Axis Bank, Nykaa, Flipkart, and Urban Company.** The report records official career pages. HDFC Bank links to its RippleHire tenant. Flipkart's robots URL redirected to the home page during inspection. These sources still need a verified, permitted listing method and completeness checks. [HDFC Bank](https://www.hdfc.bank.in/careers) · [Axis Bank](https://www.axis.bank.in/careers) · [Nykaa](https://careers.nykaa.com/) · [Flipkart](https://www.flipkartcareers.com/jobslist) · [Urban Company](https://careers.urbancompany.com/)
- **UBS.** The official BrassRing professional portal embedded 50 records out of 604 reported. Eighteen were in India and included descriptions. Four passed the title filter. One official detail page confirmed the listing title. Posting dates and later pages remain unverified. [Official job search](https://www.ubs.com/global/en/careers/search-jobs.html)
- **Other priority checks.** The HSBC India list path is excluded by its portal robots file. MakeMyTrip's jobs API URL returned the app shell. Jio's general search uses an ASP.NET postback. Goldman Sachs links to a client-rendered Higher results page. The report records the source evidence for each. [HSBC](https://www.hsbc.com/careers/find-a-job) · [MakeMyTrip](https://careers.makemytrip.com/jobs) · [Jio](https://careers.jio.com/) · [Goldman Sachs](https://higher.gs.com/results?&page=1&sort=RELEVANCE)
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

The collector image passed an offline entry-point smoke test. The local build used the managed proxy CA as a temporary BuildKit secret. The production metadata object returned HTTP 403 from this environment, which has no configured GCP identity. Validate the Cloud Run job, scheduler, dashboard, feed generations, and authorized semantic JD review in isolation before requesting approval. See [Cloud Run staging and rollback](CLOUD_RUN.md#staging-and-rollback-for-collector-changes).

## Official portal discovery

Set `BRAVE_SEARCH_API_KEY` to query Brave. A reviewed company website also
supports discovery without a search key. Use `OPENAI_API_KEY` and
`PORTAL_DISCOVERY_MODEL` to enable optional tie-breaking among observed domains.
The model can return a candidate index and discovery still validates the evidence.

```bash
python -m collector.portal_discovery --company "HDFC Bank"
python -m collector.portal_discovery --company "HDFC Bank" --website https://www.hdfc.bank.in/careers
python -m collector.portal_discovery --unconfigured
python -m collector.portal_discovery --health /tmp/status.json
```

The CLI caches attempts locally for one day and verified results for 30 days.
Use `--force` to refresh and `--cache` to select a persistent path. Run the
collector as a module with `--status /tmp/status.json --discovery-cache /path/to/cache.json`
to discover unconfigured sources and queue configured sources after two distinct
unhealthy reports. URL differences in a health report also trigger discovery.
Health-triggered proposals leave the active registry unchanged. The Cloud Run
refresh is unchanged and this discovery step can run separately with a persistent cache.

The default CLI is read-only for the registry. For a confirmed official
corporate website, use `--apply` to persist a verified adapter proposal.
A search-inferred domain needs an explicit `--website` review before activation.
Greenhouse and Lever have live-verification and registry adapters. Other ATSs
can be identified and produce evidence, including structured job samples,
browser-observed endpoint paths, and pagination links. They require adapter
validation before activation. The browser probe limits discovery to public,
same-origin, permitted GET requests. Use `--cdp` for a local Obscura process
and `--no-browser` for HTTP-only discovery.

### Keyless discovery

Use Wikidata's official website property (P856) as the starting point for the
existing portal validator. The lookup requires an exact name or alias and a
single website claim. Ambiguous results need a reviewed corporate URL.

```bash
python -m collector.portal_discovery --company "HDFC Bank" --wikidata
python -m collector.portal_discovery --unconfigured --wikidata --no-browser
```

Wikidata leads can produce candidate evidence. To activate a supported adapter,
confirm the employer website separately and supply it with `--website` and
`--apply`. This mode does not need a Brave API key.

The [first keyless audit](keyless_portal_audit.json) covers all 51 unconfigured
companies. Wikidata returned 23 website leads. Job Seek had 14 exact normalized
name matches, including one rejected match for Titan. These figures overlap.
The automated Wikidata-seeded crawl recorded 44 unresolved and seven blocked
results. These describe the bounded crawl from the candidate websites.

The targeted follow-up confirmed BNP Paribas India Solutions' public listing
page. Pages 1, 2 and 44 exposed 10, 10 and five job links respectively. Two
official detail samples contained descriptions and posting dates. This is a
candidate for an adapter after application-link and full pagination checks.
The listed Upstox Lever and Bajaj Finserv PeopleStrong leads returned HTTP 404.
Crawl policy restricted the Flipkart TurboHire lead.

### Supplied career portal checks

The [supplied portal audit](supplied_portal_audit.json) covers 53 URLs across
51 registry entries. An initial HTTP check found structured job details for
BNP Paribas and candidate detail links for NatWest and Aditya Birla Capital.
Other URLs returned page content without confirmed listings, access
restrictions, unreviewed redirects, or HTTP errors. These are per-URL
observations and do not imply that the employer has zero vacancies.

The BNP adapter walked the official India results through linked pagination
and counted 449 distinct listing URLs, including 449 India listings and 346
with Mumbai in the listing location. Four detail samples had structured
requisition IDs, posting dates, and descriptions. The adapter includes an
opt-in description-first collection mode so unfamiliar titles reach the
existing profile matcher. The source remains staged while runtime and
application routing are evaluated.

The isolated seven-day collector trial for BNP reached its 240-second company
budget after 272 cards and emitted 71 rows. The listings-only count matched
the advertised 449, but the detail run was partial. The application URL was
visible on the official detail page, and the ATS path was excluded by its
robots file. BNP remains disabled for production collection.

NatWest's regional results and official details were validated live. The India
board exposed 49 location-specific listing rows in the first trial. The final
run deduplicated by the employer's requisition reference, finding 29 unique
requisitions and emitting 20 seven-day rows with descriptions in 23.3 seconds.
Eleven were Bengaluru and nine were Gurugram/Noida. The existing role matcher
classified six in its data or business families and fourteen as Other. This
classification is not a measured relevance evaluation. The isolated feed
build retained twenty distinct job IDs. NatWest is configured on this draft
branch and will require a staging refresh before release.
