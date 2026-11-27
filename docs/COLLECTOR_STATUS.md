# Collector status and integration audit

## Update 27 Nov 2026: coverage restore

**Why earlier runs found more jobs.** Before this repository existed, the hourly checks (24 Nov 2026) also ran
`workday_browser_search.js`, which opened each blocked Workday tenant's search page in headless Chromium with a
desktop-browser user agent. A real browser passes Cloudflare's challenge automatically, so that script got through
where the collector is blocked (144 Workday candidates in the 24 Nov 9:59 PM run). That is solving the challenge
by automation, which the project rules forbid, so it is not restored. The changes below recover coverage within
the rules.

**Workday: far fewer requests per tenant.** The adapter searched once per city term (8 terms, up to 10 pages each),
then fetched a detail page per match. Workday lists postings newest first when the search text is empty, so each
tenant is now read once, filtered to India with its country facet (`locationCountry` or `Location_Country`, the
same global India ID on every tenant) or, where there is none, its city facet (`location_facet`), and paging stops
at the first page that reaches past the window. That is usually one or two requests per tenant. If a challenge
blocks only a detail page, the role is kept from the official listing with `detailPending: true` (no description
yet; a later run fills it in) instead of being lost. Each run starts with the sources that missed out last run, and
the challenge wait budget per group is 600 s (was 240 s); challenges are still only waited out, never solved.

| Live run, 23 Workday companies, 7-day window, this container | Collected (ok + partial) | Roles kept |
|---|---|---|
| 26 Nov baseline (PR 9 code, from the table below) | 4 partial, 2 ok | — |
| 27 Nov, first run with this change | 9 ok + 1 partial (BlackRock, S&P Global via facet fallback, General Mills, J&J, Mondelez, Expedia, Nike, TransUnion, Wells Fargo; Visa partial) | 36 (10 of them description pending) |
| 27 Nov, repeat run 30 min later from the same, by then heavily used, IP | 3 ok + 3 partial | 21 |

Cloudflare's decision depends on the client IP's recent history, so results still vary run to run; the hourly Cloud
Run job and the priority ordering spread coverage across runs rather than guarantee every tenant every hour.

**Official non-Workday sites (task 4).** Checked each blocked tenant's own career site and robots.txt:

| Company | Result |
|---|---|
| PepsiCo | **New `jibe` adapter** on www.pepsicojobs.com `/api/jobs` (robots.txt: Allow /, crawl-delay 5, honoured). Live: 100 India listings, 1 kept. |
| S&P Global | **`jibe`** on careers.spglobal.com. Live: 52 India listings, 2 kept. |
| Synchrony | **`radancy`** on www.synchronycareers.com (`/en/search-jobs/results` allowed). Live: 15 India listings (Hyderabad), 0 kept. |
| Deutsche Bank | careers.db.com is a client-rendered app; no public listing service found. Stays on Workday. |
| Nike | careers.nike.com only links to Workday (and an Avature talent community, no jobs). Stays on Workday. |
| General Mills, Target, Expedia, Allstate, Pfizer, DBS, Pernod Ricard, LSEG, Kenvue, TransUnion, Coca-Cola, Visa | Career pages link straight to their Workday tenant; no other official listing. Stay on Workday. |
| J&J | careers.jnj.com answers 403 to automated reads. Stays on Workday. |
| Morningstar | careers site redirects to morningstar.com (202, no listing); Workday site `Americas` has no India roles: needs the India site name. |
| BlackRock | careers.blackrock.com is Radancy but robots.txt disallows search; stays on Workday (collected in run 1). |

The Workday tenant of each replaced source is kept in `workday_tenant` for reference.

**Robots.txt decision (task 5).** Meet chose on 27 Nov 2026 to keep the SuccessFactors RSS feeds (Colgate, Standard
Chartered, ANZ, Reckitt, Asian Paints, Tata Consumer) and the Radancy search for L'Oréal, Intuit and Optum. No other
robots-disallowed source is added without asking.

**Candidates (task 6).** Rubric v2 completed with dated evidence in each entry's `decision`; none reaches 8, so all
seven stay `enabled: false`. Coinbase (14% cut, May 2026), GitLab (14% cut and exit from 22 countries, 2026) and
TomTom (300 cuts 2025, 200 more Oct 2026) fail the crisis gate; Twilio 6, Elastic 6, Agoda 4, Oportun 3.

**No-integration companies (task 7), batch 1.** Kotak Mahindra Bank is now collected from its Oracle Recruiting
Cloud site (hcbt.fa.em2.oraclecloud.com, site CX; live: 716 India listings, 0 analytics roles this week). Probed
Greenhouse, Lever, SmartRecruiters and Ashby boards for 20 Indian consumer-tech names (Nykaa, Media.net, Netcore,
PhonePe, Flipkart, Myntra, Upstox, Urban Company, Angel One, MakeMyTrip, Zomato/Blinkit, JioStar, Tata Digital,
Info Edge, Uber, AB InBev, Sainsbury's, Novo Nordisk, Marico, Godrej): no live India board (only empty test
postings). HDFC Bank and Axis Bank use RippleHire, Aditya Birla Capital PeopleStrong and Flipkart TurboHire, all
client-rendered with no public listing service; ICICI Prudential, ICICI Lombard and L&T Finance answer 403.

**LLM evidence (task 8).** Evidence quotes that differ from the JD only in whitespace or typographic quotes and
dashes are mapped back to the exact JD substring (`verbatim_excerpt`), which is what gets stored; different words
are still rejected.


Live run: 26 Nov 2026, `python3 collector/collector.py --days 30 --workers 4` from a cloud container (datacenter
IP, the same class of network as the Cloud Run job). The baseline run of the previous code from the same
container just before reproduced production's figures (29 ok / 33 failed / 50 unconfigured, against production's
28 / 34 / 50).

| | Before (baseline, same container) | After (this change) |
|---|---|---|
| Companies in configuration | 112 | 119 (112 + 7 disabled candidates) |
| Collected without errors (`ok`) | 29 reported, including 1 false success (Visa, 0 listings) and 1 hidden empty source (M&S) | **38**, each with listings |
| Partial (listings read, then blocked) | counted as failed | 4 |
| Blocked by rate limit/challenge | 24 | 17 (all Workday) |
| Failed (error) / empty | 9 / not detected | 1 / 1 (both reclassified as unconfigured after this run) |
| No integration | 50 | 53 (see corrections below) |
| Roles kept (30-day window) | 220 | 426 |
| Run time | 247 s | 474 s (Workday tenants are paced as one group) |

States are defined in `collector/collector.py` (`source_state`). Only `ok` counts as successful. `verified: true` in
`ats_config.json` is set only for sources that were `ok` in this live run; every entry also carries
`last_live_check`.

## Root causes and fixes

1. **Oracle (JPMorganChase, American Express, Tata Capital, Marks & Spencer) — all four failed.** The finder value
   `Remote India` was put into the URL with a raw space, and `urllib` rejected the URL (`InvalidURL: URL can't contain
   control characters`) before any request was sent. Finder values are now percent-encoded. JPMC (56 kept), Amex
   (37) and Tata Capital (4) collect again. The M&S site answers but holds no India requisitions, so it is now
   unconfigured with that reason instead of being counted.
2. **Workday HTTP 429 (Cloudflare managed challenge).** The 429s carry `cf-mitigated: challenge` with an HTML body and
   no `Retry-After`. They are reputation and rate based: from this IP the first one or two requests to a tenant often
   succeed and later ones are challenged, and the challenge does not clear within 90 s. The old collector made it
   worse by querying up to four Workday tenants in parallel (all tenants share one Cloudflare zone), pacing at 1 s, and
   fetching a detail page for every title match regardless of age. Changes:
   - all `*.myworkdayjobs.com` tenants are paced as one rate group (one request per 3 s) and run in one worker lane, so
     waiting never starves other career sites;
   - challenges and 429s are waited out at most twice (20 s, 60 s; `Retry-After` honoured) within a shared budget per
     rate group, then reported as `blocked`; only companies on the exact blocked host are skipped;
   - the listing's `Posted N Days Ago` label skips detail requests for postings that are certainly outside the window;
   - listings read before a block are kept and the source is reported `partial`.
   The challenge itself is never solved, bypassed, or evaded (no browser automation, header spoofing, alternate
   hosts, or proxies). Where the company runs its own career site that robots.txt permits, the collector now reads
   that official site instead: Mastercard, Procter & Gamble, Adobe (Phenom), Barclays (Radancy). 17 Workday tenants
   remain blocked from this network; see limitations.
3. **Misleading success metric.** `successful` was `error is None`, so a source that returned nothing (Visa: 0
   postings on an abandoned SmartRecruiters slug; M&S) counted as a success, partial results counted as failures,
   and `configured` included companies with no integration. Each source now gets a `state`, and `coverage` reports
   `ok`, `empty`, `partial`, `blocked`, `failed`, `skipped`, `unconfigured` and `disabled` separately. The feed's
   safety check also refuses to publish when no source is `ok` or `partial` (previously empty sources passed it).
   The dashboard's *Collection health* shows the state, the error and the listed/kept counts per source.
4. **Bank of America HTTP 403.** The search service intermittently refuses large pages, and it only serves offsets
   within the first `rows` results, so the old 500-row paging could never have read past job 500. It now makes a
   single request for all jobs (2,090 listed), retries the intermittent 403 with backoff, and reports a short answer.
5. **Incorrect portal configurations.** Visa moved to Workday (`corporate.visa.com/en/jobs` redirects to
   `visa.wd5.myworkdayjobs.com/Visa`). Kenvue is `kenvue.wd5/kenvue`, not `wd1/KenvueCareers` (422). NatWest
   (`natwestgroup`, 404), Walmart (`WalmartExternal`, 422), Ralph Lauren (401) and Nomura (`Nomura_Campus`, 422) had
   invalid Workday sites; PhonePe's Greenhouse board was removed (404). These are now corrected or marked
   unconfigured with the evidence, instead of failing every run.
6. **New reusable adapters.** `phenom` (Phenom People search service, India facet), `avature` (server-rendered
   search pages + JSON-LD), a generalized `radancy` parser (several markup variants, configurable path prefix),
   EU-hosted Lever boards (`api_host`), retries for transient 5xx/timeouts, and per-source retry statuses. New live
   sources: GSK, Lowe's (Phenom) and Tesco (Avature), previously without integration.

## Automatic JD review

Production `meta.json` shows `semantic_review: {"enabled": false}`. That result is returned only when
`OPENAI_API_KEY` or `JD_LLM_MODEL` is missing on the Cloud Run job, so the feature is not configured there yet; run
`scripts/enable_automatic_jd_review.sh` (see `docs/CLOUD_RUN.md`). The disabled state now names the missing
setting. Verified on 26 Nov 2026 against the real OpenAI API (`gpt-4.1-mini`) with today's 424 collected roles and a
GCS-like bucket with generation preconditions: 65 calls, 50 reviews accepted with verbatim evidence, 15 rejected
(evidence not verbatim), actual spend $0.039 against a $0.08 test budget, 359 descriptions deferred by the budget
before any request was sent; a second run made 0 calls and served 50 reviews from the persistent cache. Fixes: a
single malformed or empty model output no longer stops the remaining reviews, a failed API call releases its budget
reservation, rate limits and 5xx are retried once, and the run summary reports cached, invalid, deferred and
stopped counts. The dashboard previously read a non-existent `monthly_call_limit` field and always showed "/0".

## Scheduled and manual refresh

The dashboard is behind Identity-Aware Proxy and this environment has no Google Cloud credentials, so the Cloud
Scheduler trigger and the deployed manual-refresh button could not be exercised live. The endpoints are now covered
by tests (unconfigured, cross-site refusal, one execution per click, no second execution while one is running), and
the collector image's import check passes with the new module layout. Verify in Cloud Shell:

```bash
gcloud run jobs executions list --job job-ai-feed-refresh --region us-central1 --limit 5
```

## Genuine external limitations

| Source | Limitation | Evidence (26 Nov 2026) |
|---|---|---|
| 17 Workday tenants (BlackRock, S&P Global, J&J, TransUnion partially; Morningstar, General Mills, LSEG, Visa, Deutsche Bank, Diageo, Target, Expedia, Kenvue, Nike, Synchrony, Allstate, Coca-Cola, DBS, PepsiCo, Pernod Ricard, Pfizer) | Cloudflare managed challenge on the Workday API for datacenter clients | `HTTP 429`, `cf-mitigated: challenge`, persists after 90 s; results vary run to run (Nike succeeded in the baseline) |
| BlackRock, Capital One (Radancy), Nomura (SuccessFactors RSS), Google | Official listing exists but robots.txt disallows the path, so it is not used | robots.txt checked with `urllib.robotparser` |
| NatWest, Equifax | Career site answers a Cloudflare challenge (403 "Just a moment") | |
| HSBC | Avature results rendered client-side; RSS feed empty | |
| Goldman Sachs | Client-rendered app on a non-public GraphQL API | |
| UBS | BrassRing app with session-bound search | |
| Uber | Old search endpoint removed (`ERR_MISSING_HANDLER`) | |
| Live dashboard | Behind IAP; not reachable without your Google identity | `Invalid IAP credentials: empty token` |

**Decision for you (robots.txt):** several sources that already worked before this change are disallowed by their
robots.txt for automated clients: the SuccessFactors RSS feeds (Colgate, Standard Chartered, ANZ, Reckitt, Asian
Paints, Tata Consumer) and the Radancy search for L'Oréal, Intuit and Optum. They are official, low-volume feeds and
were left unchanged, but no *new* source was added where robots.txt disallows the path. Decide whether to keep them.

## Expansion candidates (configured, not enabled)

Seven screening-queue employers have live-checked adapters and dated evidence in `ats_config.json` (`evidence`),
with `"enabled": false`: Coinbase, Twilio and Oportun (India-remote), Elastic and GitLab (Bengaluru), Agoda
(Gurugram, weak evidence) and TomTom (Pune, EU Lever). The register requires culture and stability evidence that
could not be verified here, so none is approved by name recognition. Set `"enabled": true` after completing the
rubric. Their status shows as `disabled` and is excluded from `configured`.

## Per-source result of the live run

| Company | System | State | Listed | In cities | Kept | Note |
|---|---|---|---|---|---|---|
| ANZ | sf_rss | ok | 45 | 22 | 10 |  |
| Adobe | phenom | ok | 56 | 56 | 5 |  |
| Amazon | amazon | ok | 672 | 645 | 90 |  |
| American Express | oracle | ok | 73 | 73 | 37 |  |
| Asian Paints | sf_rss | ok | 104 | 62 | 4 |  |
| AstraZeneca | eightfold | ok | 39 | 18 | 5 |  |
| Bank of America | bofa | ok | 2090 | 88 | 4 |  |
| Barclays | radancy | ok | 262 | 257 | 56 |  |
| CRED | lever | ok | 10 | 8 | 2 |  |
| Colgate-Palmolive | sf_rss | ok | 43 | 8 | 4 |  |
| Experian | smartrecruiters | ok | 44 | 15 | 5 |  |
| FedEx | paradox | ok | 18 | 18 | 1 |  |
| GSK | phenom | ok | 196 | 97 | 20 |  |
| Groww | greenhouse | ok | 9 | 8 | 0 |  |
| H&M | smartrecruiters | ok | 110 | 55 | 0 |  |
| Hindustan Unilever | radancy | ok | 23 | 15 | 2 |  |
| Intuit | radancy | ok | 50 | 28 | 3 |  |
| JPMorganChase | oracle | ok | 271 | 265 | 56 |  |
| L'Oréal India | radancy | ok | 12 | 8 | 0 |  |
| Lowe's | phenom | ok | 47 | 47 | 15 |  |
| MSCI | icims | ok | 7 | 5 | 0 |  |
| Mastercard | phenom | ok | 140 | 136 | 14 |  |
| Meesho | lever | ok | 60 | 58 | 1 |  |
| Mondelez | workday | ok | 92 | 36 | 12 |  |
| Morgan Stanley | eightfold | ok | 70 | 70 | 6 |  |
| NielsenIQ | smartrecruiters | ok | 85 | 51 | 16 |  |
| Optum (UnitedHealth) | radancy | ok | 216 | 105 | 28 |  |
| PayPal | eightfold | ok | 32 | 30 | 9 |  |
| Procter & Gamble | phenom | ok | 35 | 17 | 2 |  |
| Razorpay | greenhouse | ok | 25 | 20 | 1 |  |
| Reckitt | sf_rss | ok | 55 | 4 | 1 |  |
| Spotify | lever | ok | 97 | 1 | 0 |  |
| Standard Chartered | sf_rss | ok | 77 | 30 | 2 |  |
| Swiggy | smartrecruiters | ok | 149 | 60 | 2 |  |
| Tata Capital | oracle | ok | 891 | 799 | 4 |  |
| Tata Consumer Products | sf_rss | ok | 53 | 52 | 0 |  |
| Tesco | avature | ok | 46 | 46 | 0 |  |
| Wells Fargo | workday | ok | 40 | 29 | 5 |  |
| BlackRock | workday | partial | 20 | 14 | 3 | blocked: HTTP 429 (challenge) from blackrock.wd1.myworkdayjobs.com after 2 retries |
| Johnson & Johnson | workday | partial | 5 | 5 | 0 | blocked: HTTP 429 (challenge) from jj.wd5.myworkdayjobs.com after 0 retries |
| S&P Global | workday | partial | 7 | 2 | 0 | blocked: HTTP 429 (challenge) from spgi.wd5.myworkdayjobs.com after 0 retries |
| TransUnion CIBIL | workday | partial | 10 | 10 | 1 | blocked: HTTP 429 (challenge) from transunion.wd5.myworkdayjobs.com after 0 retries |
| Marks & Spencer | none | unconfigured | 0 | 0 | 0 | 2026-11-26: Oracle site fa-eqid-saasfaprod1 CX_1 answers but holds 0 India requisitions (keyword Bengaluru/India: 0); M&S India hiring site not identified. Previously counted as successful. (state in this run: empty) |
| Allstate | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from allstate.wd5.myworkdayjobs.com after 0 retries |
| Coca-Cola | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from coke.wd1.myworkdayjobs.com after 0 retries |
| DBS Bank | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from dbs.wd3.myworkdayjobs.com after 0 retries |
| Deutsche Bank | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from db.wd3.myworkdayjobs.com after 0 retries |
| Diageo India | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from diageo.wd3.myworkdayjobs.com after 0 retries |
| Expedia | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from expedia.wd108.myworkdayjobs.com after 0 retries |
| General Mills | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from genmills.wd1.myworkdayjobs.com after 0 retries |
| Kenvue | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from kenvue.wd5.myworkdayjobs.com after 0 retries |
| LSEG | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from lseg.wd3.myworkdayjobs.com after 0 retries |
| Morningstar | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from morningstar.wd5.myworkdayjobs.com after 0 retries |
| Nike | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from nike.wd1.myworkdayjobs.com after 0 retries |
| PepsiCo | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from pepsico.wd1.myworkdayjobs.com after 0 retries |
| Pernod Ricard | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from pernodricard.wd3.myworkdayjobs.com after 0 retries |
| Pfizer | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from pfizer.wd1.myworkdayjobs.com after 0 retries |
| Synchrony | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from synchronyfinancial.wd5.myworkdayjobs.com after 0 retries |
| Target | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from target.wd5.myworkdayjobs.com after 0 retries |
| Visa | workday | blocked | 0 | 0 | 0 | blocked: HTTP 429 (challenge) from visa.wd5.myworkdayjobs.com after 0 retries |
| Ralph Lauren | none | unconfigured | 0 | 0 | 0 | 2026-11-26: ralphlauren.wd5 site 'RalphLaurenCareers' answers HTTP 401; careers.ralphlauren.com is a separate app with no confirmed public listing. (state in this run: failed) |
| Agoda | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| Coinbase | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| Elastic | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| GitLab | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| Oportun | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| TomTom | lever | disabled | 0 | 0 | 0 | configured but not enabled |
| Twilio | greenhouse | disabled | 0 | 0 | 0 | configured but not enabled |
| AB InBev | none | unconfigured | 0 | 0 | 0 | Greenhouse board 'abinbev' has no India roles; India GCC hiring system not found |
| Aditya Birla Capital | none | unconfigured | 0 | 0 | 0 | careers.adityabirlacapital.com: 502 through proxy |
| Angel One | none | unconfigured | 0 | 0 | 0 | angelone.in/careers is JS-rendered |
| Axis Bank | none | unconfigured | 0 | 0 | 0 | RippleHire (axisbank.ripplehire.com) JS app; no public JSON confirmed |
| Axis Max Life | none | unconfigured | 0 | 0 | 0 | no machine-readable listing found |
| BNP Paribas | none | unconfigured | 0 | 0 | 0 | group.bnpparibas careers answers 403 to automated reads |
| Bajaj Allianz (General & Life) | none | unconfigured | 0 | 0 | 0 | careers page 404 |
| Bajaj Finance | none | unconfigured | 0 | 0 | 0 | bajajfinserv.in/careers redirects to home page; system not identified |
| Bajaj Finserv | none | unconfigured | 0 | 0 | 0 | same site as Bajaj Finance; system not identified |
| Bharti Airtel | none | unconfigured | 0 | 0 | 0 | airtel.in/careers did not answer |
| Flipkart | none | unconfigured | 0 | 0 | 0 | flipkartcareers.com is JS-rendered |
| Godrej Consumer Products | none | unconfigured | 0 | 0 | 0 | godrejcareers.com listing is JS-rendered |
| Goldman Sachs | none | unconfigured | 0 | 0 | 0 | 2026-11-26: higher.gs.com is a client-rendered app backed by a non-public GraphQL API. |
| Google | none | unconfigured | 0 | 0 | 0 | 2026-11-26: google.com robots.txt disallows /about/careers/applications/jobs/results; not collected automatically. |
| HDFC Bank | none | unconfigured | 0 | 0 | 0 | RippleHire (hdfcbank.ripplehire.com) JS app; no public JSON confirmed |
| HDFC ERGO | none | unconfigured | 0 | 0 | 0 | careers page 404 |
| HDFC Life | none | unconfigured | 0 | 0 | 0 | careers page 404 |
| HSBC | none | unconfigured | 0 | 0 | 0 | 2026-11-26: Avature site mycareer.hsbc.com renders results client-side and its RSS feed is empty; no server-rendered listing. |
| ICICI Bank | none | unconfigured | 0 | 0 | 0 | icicicareers.com returns a JS redirect shell; no JSON listing |
| ICICI Lombard | none | unconfigured | 0 | 0 | 0 | careers page 403 |
| ICICI Prudential Life | none | unconfigured | 0 | 0 | 0 | careers page 403 |
| IDFC First Bank | none | unconfigured | 0 | 0 | 0 | careers.idfcfirstbank.com has a broken TLS certificate |
| IndiGo | none | unconfigured | 0 | 0 | 0 | careers.goindigo.in answers 403 |
| Info Edge (Naukri) | none | unconfigured | 0 | 0 | 0 | careers.infoedge.in answers 403 |
| Jio Platforms | none | unconfigured | 0 | 0 | 0 | careers.jio.com is an ASP.NET form app; no JSON listing |
| JioStar | none | unconfigured | 0 | 0 | 0 | careers page not found at jiostar.com/careers |
| Kotak Mahindra Bank (incl. Kotak Securities) | none | unconfigured | 0 | 0 | 0 | kotak.com careers URL 404; system not identified |
| L&T Finance | none | unconfigured | 0 | 0 | 0 | no machine-readable listing found |
| Mahindra & Mahindra | none | unconfigured | 0 | 0 | 0 | mahindra.com/career links to a Zoho form; no JSON listing |
| MakeMyTrip | none | unconfigured | 0 | 0 | 0 | careers.makemytrip.com is JS-rendered |
| Marico | none | unconfigured | 0 | 0 | 0 | marico.com careers has no job listing in page |
| Media.net | none | unconfigured | 0 | 0 | 0 | careers.media.net listing is JS-rendered; not on Lever/Greenhouse |
| Myntra | none | unconfigured | 0 | 0 | 0 | careers.myntra.com is JS-rendered |
| NatWest | none | unconfigured | 0 | 0 | 0 | 2026-11-26: rbs.wd3 site 'natwestgroup' answers 404 (wrong site name); jobs.natwestgroup.com answers a Cloudflare challenge (403) to automated reads, so the correct Workday site could not be confirmed. |
| Netcore Cloud | none | unconfigured | 0 | 0 | 0 | netcorecloud.com/careers answers 403; not on Lever/Greenhouse |
| Nomura | none | unconfigured | 0 | 0 | 0 | 2026-11-26: India roles are on SuccessFactors careers.nomura.com (RSS works) but its robots.txt disallows /services/rss/; the configured Workday site 'Nomura_Campus' is invalid (422). Awaiting owner decision on robots policy. |
| Novo Nordisk | none | unconfigured | 0 | 0 | 0 | classic SuccessFactors (career2.successfactors.eu), no RSS |
| Nykaa | none | unconfigured | 0 | 0 | 0 | careers.nykaa.com is a Skima JS app; no public JSON confirmed |
| PhonePe | none | unconfigured | 0 | 0 | 0 | 2026-11-26: Greenhouse board 'phonepe' answers 404 (board removed); no other public listing confirmed. |
| Pidilite | none | unconfigured | 0 | 0 | 0 | pidilite.com careers has no job listing in page (reCAPTCHA form) |
| Reliance Retail (JioMart, Ajio) | none | unconfigured | 0 | 0 | 0 | careers.ril.com returns a JS shell (159 bytes); no JSON listing |
| SBI Card | none | unconfigured | 0 | 0 | 0 | sbicard.com careers did not answer |
| Sainsbury's | none | unconfigured | 0 | 0 | 0 | 2026-11-26: no India career portal found; sainsburys.jobs lists UK technology roles only. |
| Tata Digital (Tata Neu) | none | unconfigured | 0 | 0 | 0 | tataneu.com/careers is JS-rendered |
| Titan | none | unconfigured | 0 | 0 | 0 | titancompany.in/careers has no machine-readable listing (Ashby 'titan' is a different company) |
| UBS | none | unconfigured | 0 | 0 | 0 | 2026-11-26: jobs.ubs.com is a BrassRing (Kenexa) app with session-bound search; ubs.wd3 Workday site not confirmed (422). |
| Uber | none | unconfigured | 0 | 0 | 0 | 2026-11-26: www.uber.com/api/loadSearchJobsResults was removed (ERR_MISSING_HANDLER); no public listing endpoint. |
| Upstox | none | unconfigured | 0 | 0 | 0 | upstox.com/careers is JS-rendered |
| Urban Company | none | unconfigured | 0 | 0 | 0 | careers.urbancompany.com is JS-rendered |
| Walmart Global Tech | none | unconfigured | 0 | 0 | 0 | 2026-11-26: walmart.wd5 site 'WalmartExternal' answers 422 (invalid site) and careers.walmart.com renders listings client-side; no confirmed India source. |
| Zomato & Blinkit (Eternal) | none | unconfigured | 0 | 0 | 0 | Lever board 'eternal' has no roles in these cities; no other listing found |
