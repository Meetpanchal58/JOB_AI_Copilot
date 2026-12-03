# Mumbai watchlist and Workday fallback

PR #27 remains a draft. The 143 candidates in [the company-level watchlist](mumbai_candidate_watchlist.json) are 113 previously enabled Mumbai-configured employers, 14 employers selected for reconsideration from `f7f0998`, and 16 original LinkedIn candidates. The file records career portal links, evidence for Mumbai operations, native collection observations when available, and unresolved questions. The three provisional employers appear outside the 143. Macquarie's official site confirms Mumbai employees. Circana and Epsilon still need employer evidence. HighLevel remains excluded. Axis Max Life was removed from the active listing registry and the watchlist. Its retirement marker still filters listings from the feed. Historical applications are stored independently.

Current vacancies do not affect company eligibility. A confirmed Mumbai office or official Mumbai hiring evidence can justify retaining a company whose connector is unavailable or whose recent vacancy count is zero. Existing screening rules still apply, including the consulting criterion for Bain. Mumbai scope includes Navi Mumbai and Thane.

## Collection and caching

Native ATS adapters and verified employer fallbacks run first. A configured `APIFY_TOKEN` automatically enables the MobiusEngine Workday index for enabled Workday companies whose collection is blocked or partial, including those skipped after their shared host was blocked. Other ATSs, complete native results and native zero results do not trigger Apify. The index cannot mark a source healthy, establish that a job is still open, or infer a closure.

A cold refresh loads every eligible company into batches of up to 25 provider search aliases. Each Actor run requests up to 600 listing rows. A batch that reaches 600 is split to prevent one employer crowding out the rest. A saturated single-company result is marked as potentially truncated. Batches use the remaining collection budget, with up to two additional minutes on a normal full refresh. Company status reports accepted rows, cache use and provider or timing failures.

Successful responses, including empty matches, are cached for 24 hours per company, board and search window. Cloud Run uses `apify-workday-cache.json` in the private feed bucket and the existing refresh lease and generation checks. Local runs use the ignored `.apify-workday-cache.json` or an explicit `--apify-cache PATH`. Requests and caches contain public listing data. The token is sent only as a bearer header to Apify and is excluded from cache and logs.

The fallback accepts rows only from the configured HTTPS Workday board, with a Mumbai-area location, India country code, and a posting date within the collection window. It reconciles requisition IDs and posting paths with native results and closures. Feed merge preserves native detail and existing published IDs, including when a later native read uses a different requisition ID for the same posting. New Apify rows retain their provenance and are marked as pending official detail and live-status verification.

## Provider contract and costs

Apify's [public Actor build API](https://api.apify.com/v2/acts/mobiusengine~workday-jobs-api/builds/default) returned build `0.1.13`. Its published input limits `companies` to 25 and specifies `countries`, `locations`, `postedWithinDays`, `descriptionPreview` and `maxItems`. Its dataset schema declares `source`, `title`, `url`, `apply_url`, `date_posted`, `locations_derived` and `countries_derived`. The authenticated endpoint returned HTTP 401 without a token. The selected task environment has no bound `APIFY_TOKEN`, so actual authenticated responses and billing are still unverified.

The [public Actor pricing metadata](https://api.apify.com/v2/acts/mobiusengine~workday-jobs-api) lists a $0.005 startup event at the default 256 MB, plus $0.000016 per returned posting. A full 600-row request is approximately $0.01460 at those rates. The request specifies a $0.02 cap per Actor run. Split batches create additional Actor starts. Unexpired cache entries generate no Actor request. This session started zero paid Apify runs.

## Native coverage and employer evidence

The seven-day live audit attempted all 100 native sources configured when it began. It recorded 83 successful sources, seven empty, four partial, three blocked and three failed. The audit emitted 1,232 rows with zero duplicate company and requisition pairs. The separate PayU rerun moved one source from failed to successful and confirmed eight unique dated Mumbai roles. The coverage file preserves the original run totals and records the newer PayU result on its company entry.

The 40 robots-checked career portal probes returned 25 HTTP 200 responses, four redirects, a 403 challenge, a 404, and nine policy or transport errors. A reachable career page does not establish a complete inventory. Across the 143 candidates, 76 have direct Mumbai employer evidence. Another 59 have current or prior Mumbai candidates from their configured connector and still need independent presence checks. Seven need employer-specific Mumbai evidence. Bain has official Mumbai evidence and remains outside active collection under the existing consulting criterion.

Baker Hughes was the Workday fallback candidate in this sweep after its native results hit the 10-page pagination limit. No Apify coverage can be measured until an authenticated run succeeds. Native blockers also include robots restrictions for JPMorganChase, Experian and Nielsen, partial inventory for PhonePe, Deloitte and Novartis, and unresolved listing responses for Angel One and Equifax. These non-Workday sources remain outside Apify.

## Validation and merge gates

- 265 local tests passed, including unit, integration, regression and headless Chromium coverage. Tests cover the outgoing Actor contract, absent-token behavior, 28 eligible Workday companies in one refresh, cache reuse and expiry, shared full/quick bucket storage using a fake bucket, publication of fallback-only results with blocked native health, native ATS precedence, tenant and Mumbai URL filtering, posting dates, requisition deduplication and feed provenance.
- The collector container imported the refresh and fallback modules with networking disabled. Building it in the task environment required the environment CA during dependency installation. The CA was supplied to a temporary smoke-build recipe.
- A live native PayU rerun read 144 official listings and found 34 Mumbai candidates. It retained eight unique seven-day postings. All eight passed Mumbai, date and official HTTPS host assertions.
- Remaining merge gates include authenticated Actor schema and actual billing, a two-run hosted staging cache test, independent operational evidence and portal checks where indicated in the watchlist, and review of native partial or restricted companies.

## Career portal evidence for pending connectors

PR #28 configures native collection for Cargill, Sanofi, Etraveli Group and Beiersdorf. The [watchlist](mumbai_candidate_watchlist.json) retains career URLs or portal leads for the 31 employers still awaiting connectors.

| Recorded evidence | Employers | Remaining portal question |
| --- | --- | --- |
| Employer career page or jobs board with a recorded HTTP 200 | Media.net, L&T Finance, Tata Digital, Upstox, Novo Nordisk, Purplle, BookMyShow, Worldline, Netflix | Keep the recorded links. Reachability alone leaves machine-readable Mumbai inventory unverified. |
| Access restriction or challenge | HDFC Bank, Axis Bank, Google, Aon, McKinsey & Company, Microsoft, Schneider Electric, IndiGo, Bloomberg, Bayer | The watchlist records robots exclusions, unavailable robots policies, authorization redirects or a browser challenge. Confirm a permitted employer-provided route before collecting. |
| Redirect needs review | Bharti Airtel, ICICI Bank, Flipkart | Airtel's career page returned HTTP 301. ICICI Bank and Flipkart had robots-policy redirects. Check the destination and its policy before treating it as the canonical route. |
| Employer portal or inventory scope needs confirmation | Reliance Retail, UBS, Marico, ICICI Prudential Life, National Stock Exchange, Sony Pictures Networks India, Bajaj Allianz, Marks & Spencer, Urban Company | Reliance needs a Retail-specific board, UBS a public route, and Marico, Sony and Urban Company usable robots policies. ICICI Prudential's employer board is for frontline sales, Bajaj's link covers General Insurance, and the Marks & Spencer link is a help page. NSE's official jobs page reported zero vacancies, so there was no inventory to verify. |

The live seven-day Etraveli check read seven Mumbai listings and retained one dated role. The Beiersdorf check reconciled its one advertised Mumbai opening and retained that dated role. The Beiersdorf adapter reports a partial result if the page returns fewer cards than advertised.

Netflix's public career page was reachable, but its Eightfold inventory endpoint returned HTTP 403. Purplle's linked recruiting host redirected its robots policy outside the canonical path. BookMyShow's public careers page did not expose a verified complete inventory in the response. Worldline's search page loaded, but the returned HTML did not carry a verifiable listing inventory.

The native-source gaps and disabled-employer review remain separate from this portal check.
