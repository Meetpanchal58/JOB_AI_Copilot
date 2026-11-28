# Collector recovery and dashboard validation

## Registry evidence

The source registry contains 112 enabled companies and seven disabled expansion candidates. The saved coverage ledger records 80 distinct verified sources across prior runs, comprising 41 baseline sources and 39 recoveries. The 39 recoveries include six verified-zero sources within their documented scopes. The release candidate carries 64 current registry verification flags. The other 16 are prior-run baseline observations with an unset registry flag. The follow-up preserves their existing integrations and flags. None of the 112 enabled names moved to the disabled list or lost an adapter.

| Measurement | Historical main | Historical PR #11 candidate | This draft |
| --- | ---: | ---: | --- |
| Enabled registry entries | 112 | 112 | 112 |
| Sources with successful listing collection | 39 | 38 | Fresh staging run pending |
| Empty / partial | 1 / 0 | 1 / 2 | Fresh staging run pending |
| Blocked / failed / skipped | 16 / 1 / 3 | 19 / 1 / 0 | Fresh staging run pending |
| Unconfigured | 52 | 51 | Fresh staging run pending |
| Retained jobs | 174 | 176 | Fresh staging run pending |

The first two columns are the saved 27 November paired seven-day run from [the baseline report](PORTAL_COVERAGE_V2.md#live-observations-on-27-november-2026). Collector states describe one execution. The 80-source record includes successful jobs and verified zero observations across different executions. A fresh staging run is required to establish current source status, verified zeros and retention.

### Coverage limits

- Verified zeros cover Nykaa, Pidilite, Angel One, Aditya Birla Capital Limited, Godrej Consumer Products and Sainsbury’s. Angel One is scoped to the employer-linked MyNextHire board, Aditya Birla Capital to the named legal entity, Godrej to the India inventory and configured Mumbai scope, and Sainsbury’s to the employer-linked Asia sourcing board with an independent corporate India zero.
- SuccessFactors results retain provisional inventory coverage. Standard Chartered's sitemap may miss multi-location jobs. Jio Platforms covers IT & Systems, Nomura uses its official India category, and Axis Max Life covers the configured Gurugram/Gurgaon branches.
- JPMorganChase, PepsiCo and Swiggy have outstanding access or listing coverage. PhonePe remains a partial source.

### Unresolved sources

| Group | Source | Result or exact evidence needed |
|---|---|---|
| Official listing scope | Urban Company | HireZ reconciles two roles. Need employer confirmation that it is an official and complete source, or a permitted employer-linked replacement. |
| Official listing scope | AB InBev | Existing Workday inventory is GCC-only. PageUp has two 2019 listings. Current India SenseHQ remains parked pending permitted access. Need a permitted non-GCC India board or employer confirmation that GCC is the complete intended scope. |
| Official listing scope | Bajaj Finserv | The accessible linked PeopleStrong boards cover Bajaj Finance and Bajaj Finserv Health. Need an external holding-company listing or explicit Bajaj Finserv Limited entity filter. |
| Official listing scope | Zomato & Blinkit (Eternal) | Corporate careers lacks listing records. The existing Lever tenant is US-only and Blinkit's route returned 403. Need a permitted India group board with a validated brand filter or boards for both brands. |
| Official listing scope | Ralph Lauren | ABG79056 is a The Collective & Mono Brands requisition. Corporate Avature is challenge-gated. Need a permitted board for the corporate India employer or evidence that a linked partner covers the intended scope. |
| Continuation | PhonePe | The client uses one snapshot of 1,000 rows with no next action. The corporate sitemap alias returns to the same board. Need permitted continuation past the cap with distinct IDs and a terminal page, or a complete official listing with a public total. |
| Listing payload | HDFC Life | The Find Your Fit detail and list share a loader and the AJAX target is `YOUR_API_ENDPOINT`. Need the employer-published listing request with real IDs, dates, and a total or continuation. |
| Listing payload | ICICI Lombard | Corporate careers redirects to a 404 and the permitted Areas of Opportunity dialogs are placeholders. Need a permitted employer-linked jobs response with real listing rows and dates. |
| Publication date | UBS | Need original posting dates tied to BrassRing IDs and reconciled India continuation. 341542BR exposes LastUpdated. |
| Publication date | Novo Nordisk | Need a permitted employer posting date tied to careersearch IDs. 349548 remains undated and the linked SuccessFactors path is excluded. |
| Publication date | Upstox | Need an authoritative publication date. Its UI label uses creation and can fall back to the current time. |
| Publication date | Bajaj Allianz (General & Life) | Need populated Posted On for General target jobs and official external inventory for Life. |
| Publication date | Media.net | Need original posting dates and stable IDs across the relevant department listing. |
| Publication date | Info Edge (Naukri) | Need a permitted matching HTTPS detail with original posting date and complete current inventory. The legacy detail redirects to a generic HTTP path. |
| Restricted route | JPMorganChase | Oracle robots HTTP 403. Need approved feed or documented permission and working India list/detail access. |
| Restricted route | PepsiCo | Known career origins return robots HTTP 403. Need a policy-readable employer-linked India board. |
| Restricted route | Swiggy | Corporate robots returns HTML; hosted policy redirects outside the canonical path. Need a permitted corporate inventory and continuation. |
| Restricted route | Reliance Retail (JioMart, Ajio) | SAP and corporate robots return HTML. Need a readable policy for the Retail Openings path or a permitted retail board that covers the named employer. |
| Restricted route | HDFC Bank | Corporate robots HTTP 403 and RippleHire redirects to OAuth. Need a policy-readable public board or authorized feed. |
| Restricted route | ICICI Bank | Recruiting robots redirects to a noncanonical application path and esourcing requires sign-in. Need a permitted external board. |
| Restricted route | Axis Bank | RippleHire robots redirects to authorization. HirePro ARISE is cohort-only. Need permitted experienced-hire inventory. |
| Restricted route | Marico | SenseHQ robots returns HTML. Need readable policy or permitted employer-linked listing. |
| Restricted route | Bharti Airtel | Darwinbox robots redirects to login. Need a readable policy or permitted public alternate. |
| Restricted route | Flipkart | Corporate robots redirects to /index and TurboHire disallows all. HirePro is campus-only. Need a permitted experienced-hire board. |
| Restricted route | Myntra | Careers robots redirects outside the canonical path and the jobs host returns HTML. Need a policy-readable employer-linked inventory. |
| Restricted route | Google | Jobs/results is excluded and the alternate policy redirects outside the canonical path. Need a Google-published permitted inventory. |
| Restricted route | ICICI Prudential Life | Both known recruiting origins return robots HTTP 503. Need readable policy permitting a dated listing or an employer-linked alternate. |
| Restricted route | IndiGo | Corporate and careers origins return robots HTTP 403. Need a permitted employer-linked listing. |
| Restricted route | L&T Finance | The parent `/CPortal/GeneralOpening.aspx` is excluded and AI Labs is a separate scope. Need a permitted parent inventory. |
| Restricted route | MakeMyTrip | Careers robots responds with HTML. Need readable policy or a permitted employer-linked target-location inventory. |
| Restricted route | Marks & Spencer | Darwinbox robots redirects outside the canonical path. Need permitted India joint venture inventory. |
| Restricted route | Tata Digital (Tata Neu) | Dedicated career site is deactivated and the group listing POST returned HTTP 403. Need an active tenant or a permitted exact company facet. |
