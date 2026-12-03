# Mumbai refresh diagnosis, 04 December 2026

The dashboard's 12:22 AM IST baseline is the full refresh from `job-ai-feed-refresh-svmb9`. The Cloud Run execution metadata, Cloud Logging entries, supplied log export, and Cloud Storage `meta.json` generation `1796324036466003` agree. The execution published at 12:23:56 AM IST and succeeded. The feed held 1,627 roles, including two new roles. The execution template references Secret Manager secret `APIFY_TOKEN`, version `2`. The secret value was not accessed.

The 143-candidate watchlist reconciles as follows. The production registry has 172 records including 38 disabled records across the broader registry. Eight disabled records belong to the watchlist. Bain is the remaining watchlist entry, excluded under the existing consulting criterion.

| Candidate state | Production baseline | Draft configuration |
| --- | ---: | ---: |
| Collected | 58 | 58 baseline + Novo Nordisk |
| Partial | 2 | 2 baseline |
| Blocked | 34 | 34 baseline |
| Failed | 3 | 3 baseline |
| Empty | 6 | 6 baseline |
| Pending connector | 31 | 30 |
| Disabled within watchlist | 8 | 8 |
| Excluded from registry | 1 | 1 |
| Total | 143 | 143 |

The production configured total is 103. The draft configures 104. The after column compares the baseline with the verified addition and retains the baseline states for other sources. Deutsche Bank remains native-blocked when the index recovers its listings, so it is counted only once. The 103 logged company identifiers and native states match the published report.

The preceding scheduled execution, `job-ai-feed-refresh-fvhkg`, logged 99 configured company identifiers. Beiersdorf, Cargill, Etraveli Group, and Sanofi are the four added IDs in the baseline. There were no removed IDs. The baseline metadata explicitly records full mode. The prior execution's feed metadata and mode field were not available as a retained object generation. The available scheduled-job coverage logs from December 1 through the baseline report configured counts of 95, 96, 99, and 103. No matching 117-source execution report was found in those logs, so the source-ID and refresh-mode comparison for 117 remains unresolved.

## Blocked and partial native sources

All 28 blocked Workday sources were eligible and received hits from the persistent 24-hour Apify cache. The execution metadata records no live Actor fetch or fallback errors for those companies. The batch sizes in metadata describe cached responses. Eight companies accepted 22 listings in total. The accepted listings remain Unverified. This execution made zero Actor calls on those eligible sources, so there were no new Actor calls to charge to it. Charges for the earlier cache-filling runs are unverified. The remaining eight companies use non-Workday adapters and were ineligible.

| Company | ATS | Native state | Native reason | Apify eligibility and outcome |
| --- | --- | --- | --- | --- |
| S&P Global | workday | blocked | blocked: cooldown for spgi.wd5.myworkdayjobs.com until 2026-12-03T19:30:06.327094+00:00 | Eligible. Cache hit. Accepted 2. No error reported. |
| Cargill | radancy | blocked | blocked: robots.txt unavailable for https://careers.cargill.com: HTTP Error 403: Forbidden | Ineligible. Non-Workday ATS. |
| Morgan Stanley | workday | blocked | blocked: cooldown for ms.wd5.myworkdayjobs.com until 2026-12-03T19:30:09.276084+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Morningstar | workday | blocked | blocked: cooldown for morningstar.wd5.myworkdayjobs.com until 2026-12-03T19:30:12.291204+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| General Mills | workday | blocked | blocked: cooldown for genmills.wd1.myworkdayjobs.com until 2026-12-03T19:30:15.284077+00:00 | Eligible. Cache hit. Accepted 5. No error reported. |
| Tata AIG | sf_rss | blocked | blocked: robots.txt unavailable for https://careers.tataaig.com: HTTP Error 406: Not Acceptable | Ineligible. Non-Workday ATS. |
| JPMorganChase | oracle | blocked | blocked: cooldown for jpmc.fa.oraclecloud.com until 2026-12-03T19:30:07.616982+00:00 | Ineligible. Non-Workday ATS. |
| BNP Paribas | bnp_paribas | blocked | blocked: cooldown for group.bnpparibas until 2026-12-03T19:30:07.784841+00:00 | Ineligible. Non-Workday ATS. |
| Experian | smartrecruiters | blocked | blocked: robots.txt excludes /jobs on https://jobs.experian.com | Ineligible. Non-Workday ATS. |
| Nielsen | smartrecruiters | blocked | blocked: robots.txt excludes /v1/companies/TheNielsenCompany/postings on https://api.smartrecruiters.com | Ineligible. Non-Workday ATS. |
| LSEG | workday | blocked | blocked: cooldown for lseg.wd3.myworkdayjobs.com until 2026-12-03T19:30:21.633845+00:00 | Eligible. Cache hit. Accepted 1. No error reported. |
| Visa | workday | blocked | blocked: cooldown for visa.wd5.myworkdayjobs.com until 2026-12-03T19:30:24.288796+00:00 | Eligible. Cache hit. Accepted 1. No error reported. |
| Deutsche Bank | workday | blocked | blocked: cooldown for db.wd3.myworkdayjobs.com until 2026-12-03T19:30:27.636462+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Mondelez | workday | blocked | blocked: cooldown for mdlz.wd3.myworkdayjobs.com until 2026-12-03T19:30:36.591608+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Diageo India | workday | blocked | blocked: cooldown for diageo.wd3.myworkdayjobs.com until 2026-12-03T19:30:39.604419+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| DBS Bank | workday | blocked | blocked: cooldown for dbs.wd3.myworkdayjobs.com until 2026-12-03T19:30:45.668757+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Pfizer | workday | blocked | blocked: cooldown for pfizer.wd1.myworkdayjobs.com until 2026-12-03T19:30:48.285261+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| TransUnion CIBIL | workday | blocked | blocked: cooldown for transunion.wd5.myworkdayjobs.com until 2026-12-03T19:33:29.449974+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Apollo Global Management | workday | blocked | blocked: cooldown for athene.wd5.myworkdayjobs.com until 2026-12-03T19:30:51.294363+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Ares Management | workday | blocked | blocked: cooldown for aresmgmt.wd1.myworkdayjobs.com until 2026-12-03T19:30:57.337567+00:00 | Eligible. Cache hit. Accepted 2. No error reported. |
| Baker Hughes | workday | blocked | blocked: cooldown for bakerhughes.wd5.myworkdayjobs.com until 2026-12-03T19:31:00.280723+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| IQVIA | workday | blocked | blocked: cooldown for iqvia.wd1.myworkdayjobs.com until 2026-12-03T19:31:03.307671+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| ISS STOXX | workday | blocked | blocked: cooldown for issgovernance.wd1.myworkdayjobs.com until 2026-12-03T21:31:16.401925+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Kantar | workday | blocked | blocked: cooldown for kantar.wd3.myworkdayjobs.com until 2026-12-03T19:31:12.600347+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| M&G Global Services | workday | blocked | blocked: cooldown for mgpru.wd3.myworkdayjobs.com until 2026-12-03T19:31:18.649328+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Maersk | workday | blocked | blocked: cooldown for maersk.wd3.myworkdayjobs.com until 2026-12-03T19:31:24.669740+00:00 | Eligible. Cache hit. Accepted 6. No error reported. |
| Marsh McLennan | workday | blocked | blocked: cooldown for mmc.wd1.myworkdayjobs.com until 2026-12-03T21:31:23.532903+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| PwC | workday | blocked | blocked: cooldown for pwc.wd3.myworkdayjobs.com until 2026-12-03T19:31:30.686021+00:00 | Eligible. Cache hit. Accepted 3. No error reported. |
| RELX / LexisNexis | workday | blocked | blocked: cooldown for relx.wd3.myworkdayjobs.com until 2026-12-03T19:31:36.662018+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| TIAA | workday | blocked | blocked: cooldown for tiaa.wd1.myworkdayjobs.com until 2026-12-03T19:31:42.333955+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Trafigura | workday | blocked | blocked: cooldown for trafigura.wd3.myworkdayjobs.com until 2026-12-03T19:31:48.654135+00:00 | Eligible. Cache hit. Accepted 2. No error reported. |
| Priceline | workday | blocked | blocked: cooldown for priceline.wd1.myworkdayjobs.com until 2026-12-03T19:31:54.339087+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Russell Investments | workday | blocked | blocked: cooldown for russell.wd5.myworkdayjobs.com until 2026-12-03T19:32:00.330963+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| YouGov | workday | blocked | blocked: cooldown for yougov.wd103.myworkdayjobs.com until 2026-12-03T19:32:06.682383+00:00 | Eligible. Cache hit. Accepted 0. No error reported. |
| Novartis | novartis | partial | ValueError: Listing count mismatch: 119 of 123 advertised jobs | Ineligible. Non-Workday ATS. |
| PhonePe | phonepe | partial | RuntimeError: PhonePe snapshot reached its observed 1,000-row cap; completeness is unverified | Ineligible. Non-Workday ATS. |


All blocked Workday native errors were host cooldowns. These preserve the collector's prior backoff state. Production metadata shows that the fallback still ran its cache path after native collection. This evidence does not establish a fallback defect, so native-first behavior, batching, cache policy, and Unverified handling were preserved. The native failures for Angel One, ServiceNow, and Equifax were outside the Workday scope.

## Pending employer review

The grouped Cloud request was rejected because the published configuration did not allow the requested network access. The running policy was verified after the rejection. HTTPS CONNECT failed with proxy HTTP 403 for 47 of 53 checked hosts, and six robots URLs returned origin HTTP 200. These probe results establish transport only. The portal blockers below also use recorded employer-specific evidence from the watchlist. The baseline review left all 31 pending. The follow-up below records the Novo Nordisk recovery.

| Company | Official portal or supplied lead | Blocker | Evidence needed to enable |
| --- | --- | --- | --- |
| Reliance Retail (JioMart, Ajio) | [Portal](https://rcareers.ril.com/) | The group board includes non-Retail roles. The dedicated Retail board has no usable robots policy in the recorded check. A permitted Retail-specific inventory is required. | Permitted Retail-specific listing or reliable Retail business-unit filter. |
| Media.net | [Portal](https://careers.media.net/) | The employer page is reachable, but the JavaScript-rendered board has no validated listing feed with stable IDs and original posting dates. | Complete employer-published list with stable IDs and original dates. |
| UBS | [Portal](https://www.ubs.com/global/en/careers/about-us/locations/india.html) | The official BrassRing search supplies a session-bound first page. Public continuation and original posting dates remain unverified. | Permitted public continuation with complete counts and original dates. |
| HDFC Bank | [Portal](https://www.hdfc.bank.in/careers) | Corporate robots returned HTTP 403. The linked RippleHire robots route redirects to authorization. | A readable permitted RippleHire policy or alternate official board. |
| ICICI Bank | [Portal](https://careers.icici.bank.in/) | Current and prior careers robots URLs redirect outside their canonical policy paths. The alternative e-sourcing portal requires sign-in. | Permitted public experienced-hire inventory with a canonical robots policy. |
| Axis Bank | [Portal](https://www.axis.bank.in/careers) | RippleHire robots redirects to authorization. The reviewed HirePro ARISE route is cohort-specific and does not establish experienced-hire coverage. | Permitted experienced-hire inventory beyond the HirePro cohort. |
| Marico | [Portal](https://marico.com/india/careers/work-with-us) | The employer-linked Sense board returns HTML for robots.txt. No permitted listing route has been verified. | Readable Sense policy or permitted employer inventory. |
| Google | [Portal](https://www.google.com/about/careers/applications/jobs/results/?location=India) | The robots policy excludes the supplied jobs search path. No permitted Google-published equivalent is verified. | A permitted Google-published equivalent. |
| ICICI Prudential Life | [Portal](https://ismarthire.iciciprulife.com/Career/Default.aspx) | The employer-hosted lead covers frontline sales. Earlier recruiting policy checks failed, and no broader dated Mumbai inventory is verified. | Broader permitted inventory with dated Mumbai roles. |
| L&T Finance | [Portal](https://www.ltfinance.com/careers) | The corporate careers page is verified, but the parent job-opening route is excluded by policy. The AI Labs board covers a different employer scope. | Permitted parent-company inventory. |
| Tata Digital (Tata Neu) | [Portal](https://www.tatadigital.in/work-with-us) | The verified employer page establishes Mumbai presence. Its dedicated jobs tenant is inactive in the recorded check, and the group listing request returned HTTP 403. | Working employer-specific board or official group employer filter. |
| Upstox | [Portal](https://upstox.com/careers/) | The official jobs API returned HTTP 200 with 58 records. Seven were flagged for the careers page, six listing Mumbai. Creation and update timestamps do not establish original publication dates. The linked Darwinbox detail host redirects robots.txt outside its canonical URL, so detail access and official publication dates remain unverified. This runtime also rejects both Upstox ATS hosts at HTTPS CONNECT. | Permit the API and detail hosts, find a permitted canonical detail route, and verify original publication dates and official links for the seven public listings. |
| Aon | [Portal](https://jobs.aon.com/?country=in) | The supplied career host's robots.txt returned HTTP 403. No permitted employer-linked jobs endpoint is verified. | Permitted employer-linked listing and detail route. |
| McKinsey & Company (QuantumBlack) | [Portal](https://www.mckinsey.com/in/careers-in-india) | The careers page loads inventory from a gateway whose robots.txt returned HTTP 403. | Permitted gateway or an official replacement feed. |
| Microsoft | [Portal](https://careers.microsoft.com/v2/global/en/locations/india.html) | The original careers robots URL redirected outside its canonical policy path. The replacement application host excludes its careers route. | Permitted official listing route and dated detail pages. |
| National Stock Exchange (NSE) | [Portal](https://www.nseindia.in/static/careers-at-nse/jobs) | The official Jobs@NSE page reported no active vacancies, but the collector has no validated listing or explicit-empty parser for this board. | A live opening to verify listing structure, Mumbai filtering, dates, and links alongside the observed zero-vacancy case. |
| Schneider Electric | [Portal](https://careers.se.com/india?lang=en-US) | The supplied career host's robots.txt returned HTTP 403. A permitted listing and detail route is still needed. | A permitted official list and detail route. |
| Sony Pictures Networks India | [Portal](https://www.sonypicturesnetworks.com/current-openings) | The employer page embeds a Sense board which did not provide a usable robots policy. | Readable Sense policy or another official board. |
| Bharti Airtel | [Portal](https://airtel.darwinbox.in/ms/candidatev2/main/careers/allJobs) | The employer careers page returned HTTP 301. The supplied Darwinbox board's robots route redirected to login. A permitted destination remains unverified. | A public Darwinbox policy and listing route, or alternate official inventory. |
| Flipkart | [Portal](https://www.flipkartcareers.com/jobslist) | The corporate robots route redirected to the index. The reviewed TurboHire route disallows collection and the HirePro lead is campus-only. | Permitted non-campus inventory with Mumbai fields. |
| Bajaj Allianz (General & Life) | [Portal](https://jobs.bajajgeneral.com/bajajgeneral/) | The verified board covers General Insurance only. Target postings need an authoritative Posted On date, and no official external Life inventory is verified. | Dated General listings and a separate official Life inventory. |
| IndiGo | [Portal](https://www.goindigo.in/careers/job-search.html) | The corporate and careers origins returned HTTP 403 for robots.txt. No permitted alternate inventory is verified. | Permitted alternate public listings and details. |
| Marks & Spencer | [Portal](https://jobs.marksandspencer.com/) | The India joint venture help page establishes Mumbai presence. The employer's global Oracle lead showed no India requisitions in the recorded checks, and the India Darwinbox robots route redirected outside its canonical path. A permitted India joint venture board is still needed. | Permitted India joint-venture listings with Mumbai location and dated application details. |
| Novo Nordisk | [Portal](https://www.novonordisk.co.in/careers/find-a-job.html) | The official India careers page and Mumbai detail establish employer coverage. No permitted employer publication date tied to the career search IDs is verified, and the linked SuccessFactors route is excluded. | Working official search and original dates tied to its requisition IDs. |
| Urban Company | [Portal](https://careers.urbancompany.com/jobs) | Corporate careers robots returned HTML. The previously reviewed HireZ inventory needs employer confirmation for ownership and completeness. | Employer confirmation of a complete board and readable policy. |
| Purplle | [Portal](https://www.purplle.com/careers) | The official careers page loaded, but the linked recruiting host redirected robots.txt outside the canonical path. | A canonical recruiting policy or another employer-linked public feed. |
| Bloomberg | [Portal](https://bloomberg.com/careers) | The career page returned an HTTP 403 browser challenge. No permitted Mumbai job inventory was verified. | A permitted official complete Mumbai feed. |
| BookMyShow | [Portal](https://in.bookmyshow.com/careers/) | The official careers page loaded but did not expose a verifiable complete job inventory in the recorded response. | An authoritative count and complete dated listing route. |
| Bayer | [Portal](https://www.bayer.in/en-in/careers) | The India career origin returned HTTP 403 for robots.txt. No permitted alternate public Mumbai inventory is verified. | A permitted India inventory with Mumbai filtering. |
| Worldline | [Portal](https://jobs.worldline.com/) | The official jobs search loaded but did not expose a verifiable listing inventory in the response. A permitted Mumbai query and original detail dates remain unverified. The reviewed SuccessFactors RSS path is excluded by robots.txt. | A permitted complete Mumbai search and dated detail route, or a verified explicit empty result to test alongside populated results. |
| Netflix | [Portal](https://explore.jobs.netflix.net/careers?location=India) | The official Mumbai-filtered careers page loaded, but the underlying Eightfold inventory endpoint returned HTTP 403. | A permitted Eightfold inventory endpoint or employer-published equivalent. |


## Allowlist verification

These exact hosts returned proxy CONNECT HTTP 403 with no origin response after the grouped request.


- `rcareers.ril.com`
- `careers.ril.com`
- `careers.media.net`
- `www.ubs.com`
- `www.hdfc.bank.in`
- `careers.icici.bank.in`
- `www.axis.bank.in`
- `axisbank.ripplehire.com`
- `marico.com`
- `marico.sensehq.com`
- `airtel.darwinbox.in`
- `www.airtel.in`
- `www.flipkartcareers.com`
- `jobs.bajajgeneral.com`
- `www.google.com`
- `ismarthire.iciciprulife.com`
- `www.goindigo.in`
- `www.ltfinance.com`
- `www.tatadigital.in`
- `careers.urbancompany.com`
- `jobs.aon.com`
- `www.mckinsey.com`
- `gateway.mckinsey.com`
- `careers.microsoft.com`
- `careers.se.com`
- `www.sonypicturesnetworks.com`
- `etraveligroup.teamtailor.com`
- `www.purplle.com`
- `www.applicanttrackingsystem.co`
- `bloomberg.com`
- `www.bloomberg.com`
- `in.bookmyshow.com`
- `www.bayer.in`
- `www.beiersdorf.com`
- `explore.jobs.netflix.net`
- `netflix.eightfold.ai`
- `careers.novonordisk.com`
- `jobs.lever.co`
- `jobs.netflix.com`
- `www.bajajlifeinsurance.com`
- `www.iciciprulife.com`
- `www.novonordisk.com`
- `performancemanager.successfactors.eu`
- `career2.successfactors.eu`
- `api2.successfactors.eu`
- `service.upstox.com`
- `upstox.darwinbox.in`

The remaining six checked hosts answered their robots requests. Only the listing-specific evidence above informs enablement.

## Validation

All 276 unit, integration, security, and browser regression tests passed using the installed Chromium. An initial attempt failed to launch Playwright's missing bundled browser. The rerun used the repository's `BROWSER_EXECUTABLE` setting. A separate targeted run passed 126 collector, fallback, and refresh tests, including mocked cold and warm persistent-cache paths and native-first integration. That initial documentation batch predated the collector and native connector changes below. Production access was read-only.

## Workday recovery batch

The 12:03 AM IST cache fills matched the two baseline batch sizes and the exact 25-company and three-company Actor inputs. Both runs succeeded and their verified usage totals were USD 0.005720 and USD 0.005032, for USD 0.010752. These were earlier cache-fill charges. The baseline execution used the warm cache.

| Zero-acceptance outcome | Companies | Finding |
| --- | --- | --- |
| No rows in the returned Actor batches | Morgan Stanley, Morningstar, Mondelez, Diageo India, DBS Bank, Pfizer, TransUnion CIBIL, Apollo Global Management, IQVIA, ISS STOXX, Kantar, M&G Global Services, RELX / LexisNexis, TIAA, Priceline, YouGov | The queried index produced no matching company rows. This establishes neither a zero-vacancy employer board nor a company alias defect. |
| Older than the feed cutoff | Baker Hughes, Russell Investments | One Baker Hughes row and two Russell Investments rows were dated November 26. The production cutoff was November 27. |
| Excluded provenance | Marsh McLennan | Four rows were classified as employer sitemap results by the Actor. The fallback continues to accept Workday-indexed rows only. |
| Valid Workday board alias rejected | Deutsche Bank | All 11 returned rows had the configured host and Mumbai locations but a lowercase `/dbwebsite/` board path. The fallback accepts this verified alias alongside the native `/DBWebsite/` route. The alias changes only Deutsche Bank’s cache key, so an existing empty cache entry cannot mask the recovery. |

An isolated hosted-refresh harness used the real Actor and an in-memory feed bucket. The cold pass returned and accepted 11 Deutsche Bank listings, all Unverified. The warm pass reused the persistent-cache data and retained 11 unique feed rows. The single live Actor call (`Uev6WcG9JYcmEQh1Q`) succeeded and settled at USD 0.005176. The warm pass made zero Actor calls. The native cooldown was injected from the production failure state to exercise the fallback deterministically.

The eight non-Workday blocked or partial sources still require permitted source access or verified evidence of a complete replacement inventory. The six blocked cases are listed above. Novartis returned 119 of its 123 advertised jobs and PhonePe hit its observed 1,000-row cap. Both remain partial because completeness could not be proved. Retest the official paging against a permitted origin before modifying those adapters.

The complete deduplicated Cloud egress list for remaining source validation is in [PR29_VALIDATION_HOSTS.txt](PR29_VALIDATION_HOSTS.txt). It includes configured official Workday origins, official career pages, and documented employer-linked ATS endpoints. Granting egress does not grant permission to fetch paths excluded by the employer.

## Rollout and rollback

After CI and isolated staging pass, request approval to merge. Record the production collector and dashboard image digests, the scheduler state, and matching feed object generations before rollout. Verify the release workflow deploys the approved commit and that the production job still points at the production feed bucket with the intended secret reference. Observe the first full refresh and match the Cloud Run execution with the dashboard generation, configured count, source states, and Unverified Deutsche Bank listings.

If the release or refresh regresses, pause the affected scheduler, let in-flight work finish or cancel it, and restore the prior image digests. If a published feed also needs recovery, use the saved matching jobs and metadata generations with generation preconditions. Verify dashboard coverage before resuming the scheduler. The [Cloud Run runbook](CLOUD_RUN.md) documents the operator procedure.

## Novo Nordisk connector batch

The official India careers page supplies locale `en` to its search API. Using the page locale returned all 37 advertised India rows. The same official endpoint with the Mumbai keyword independently returned the same three Mumbai requisitions that the collector retained from the country inventory. All three first-party detail pages linked to an official Apply now target with the expected ATS tenant and exact requisition ID. The employer pages did not expose a publication date for these roles, so those dates are explicitly unknown and the roles stay out of date-based views. The integration retains the canonical employer detail as the application entry point. The collector deduplicates identical requisitions and treats inconsistent duplicate rows and count mismatches as incomplete.

NSE still publishes an explicit zero-vacancy notice and stays on the watchlist. Worldline's official sitemap returned 201 job URLs without an explicit Mumbai-area path. Its dynamic search route remains needed to verify full location coverage. The Upstox API and Darwinbox hosts are still outside the task's effective allowlist. Marks & Spencer’s global robots URL returned origin HTTP 403, and the reachable India help page does not provide an inventory.

The combined implementation passed all 282 repository tests using system Chromium. For the two new recovery paths, the before-and-after configuration is 103 → 104 configured and 31 → 30 pending across the same 143 candidates. Deutsche Bank is one existing configured source with recovered fallback listings. Novo Nordisk is the sole newly configured employer.

The first full Cloud Run staging execution, `job-ai-feed-refresh-staging-7txcq`, published successfully. Deutsche Bank's native robots request returned HTTP 429. The cold Actor batch accepted 11 Deutsche Bank listings as Unverified. The shared Deutsche Bank and Johnson & Johnson batch, `TqR8U64JbUg32J8cQ`, was the one observed refresh call and cost USD 0.005256. The combined staging execution `job-ai-feed-refresh-staging-kltlk` uses the separate staging job identity and bucket.
