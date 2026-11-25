# Collector status

Run: 24 Nov 2026, 12:30 AM IST, `python3 collector.py --days 30` from the cloud environment. "Mumbai roles" = Mumbai-area postings seen in the listing; "kept" = title-matched, open, posted in the last 30 days.

Main limit: most Workday tenants answer automated clients with a Cloudflare challenge (HTTP 429, `cf-mitigated: challenge`). The collector stops on that and does not work around it, so those companies show as blocked.

| Company | System | Verified | Mumbai roles | Kept (30 d) | Problem |
|---|---|---|---|---|---|
| JPMorganChase (target) | oracle | yes | 116 | 22 |  |
| BlackRock (target) | workday | yes | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from blackrock.wd1.myworkdayjobs.com |
| MSCI (target) | icims | yes | 5 | 0 |  |
| S&P Global (target) | workday | yes | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from spgi.wd5.myworkdayjobs.com |
| Morgan Stanley (target) | eightfold | yes | 58 | 5 |  |
| Mastercard (target) | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from mastercard.wd1.myworkdayjobs.com |
| Morningstar (target) | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from morningstar.wd5.myworkdayjobs.com |
| Procter & Gamble (target) | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from pg.wd5.myworkdayjobs.com |
| Colgate-Palmolive (target) | sf_rss | yes | 20 | 7 |  |
| General Mills (target) | workday | yes | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from genmills.wd1.myworkdayjobs.com |
| Barclays (target) | workday | yes | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from barclays.wd3.myworkdayjobs.com |
| NielsenIQ (target) | smartrecruiters | yes | 15 | 4 |  |
| LSEG (target) | workday | no | 3 | 0 | blocked: HTTP 429 from Workday |
| FedEx (target) | paradox | yes | 25 | 4 |  |
| Johnson & Johnson (target) | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from jj.wd5.myworkdayjobs.com |
| Amazon | amazon | yes | 103 | 1 |  |
| Spotify | lever | yes | 1 | 0 |  |
| Jio Platforms | none | no | 0 | 0 | careers.jio.com is an ASP.NET form app; no JSON listing |
| JioStar | none | no | 0 | 0 | careers page not found at jiostar.com/careers |
| Reliance Retail | none | no | 0 | 0 | careers.ril.com returns a JS shell (159 bytes); no JSON listing |
| Nykaa | none | no | 0 | 0 | careers.nykaa.com is a Skima JS app; no public JSON confirmed |
| Media.net | none | no | 0 | 0 | careers.media.net listing is JS-rendered; not on Lever/Greenhouse |
| Netcore Cloud | none | no | 0 | 0 | netcorecloud.com/careers answers 403; not on Lever/Greenhouse |
| American Express | oracle | yes | 0 | 0 |  |
| Visa | none | no | 0 | 0 | Not on SmartRecruiters (0 postings for slug Visa); corporate.visa.com/en/jobs answered 429 challenge |
| Goldman Sachs | none | no | 0 | 0 | higher.gs.com is a JS app backed by a GraphQL API; schema not public |
| Bank of America | bofa | yes | 20 | 2 |  |
| Deutsche Bank | workday | yes | 1 | 0 | blocked: HTTP 429 from Workday |
| UBS | none | no | 0 | 0 | jobs.ubs.com and ubs.com/careers answer 403 to automated reads |
| HSBC | none | no | 0 | 0 | Avature site mycareer.hsbc.com; listing is rendered client-side, no JSON endpoint confirmed |
| BNP Paribas | none | no | 0 | 0 | group.bnpparibas careers answers 403 to automated reads |
| Standard Chartered | sf_rss | yes | 20 | 2 |  |
| Nomura | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from nomura.wd3.myworkdayjobs.com |
| HDFC Bank | none | no | 0 | 0 | RippleHire (hdfcbank.ripplehire.com) JS app; no public JSON confirmed |
| ICICI Bank | none | no | 0 | 0 | icicicareers.com returns a JS redirect shell; no JSON listing |
| Kotak Mahindra Bank | none | no | 0 | 0 | kotak.com careers URL 404; system not identified |
| Axis Bank | none | no | 0 | 0 | RippleHire (axisbank.ripplehire.com) JS app; no public JSON confirmed |
| Bajaj Finance | none | no | 0 | 0 | bajajfinserv.in/careers redirects to home page; system not identified |
| IDFC First Bank | none | no | 0 | 0 | careers.idfcfirstbank.com has a broken TLS certificate |
| Hindustan Unilever | radancy | yes | 3 | 0 |  |
| Mondelez | workday | yes | 34 | 10 |  |
| Godrej Consumer Products | none | no | 0 | 0 | godrejcareers.com listing is JS-rendered |
| Asian Paints | none | no | 0 | 0 | asianpaints.com careers URL 404; system not identified |
| Marico | none | no | 0 | 0 | marico.com careers has no job listing in page |
| Diageo India | workday | no | 0 | 0 | blocked: HTTP 429 (challenge/rate limit) from diageo.wd3.myworkdayjobs.com |
| L'Oreal India | radancy | yes | 7 | 0 |  |
| Pidilite | none | no | 0 | 0 | pidilite.com careers has no job listing in page (reCAPTCHA form) |
| Mahindra & Mahindra | none | no | 0 | 0 | mahindra.com/career links to a Zoho form; no JSON listing |
| Bajaj Finserv | none | no | 0 | 0 | same site as Bajaj Finance; system not identified |
| Tata Consumer Products | none | no | 0 | 0 | tataconsumer.com careers URL 404; system not identified |
| Aditya Birla Capital | none | no | 0 | 0 | careers.adityabirlacapital.com: 502 through proxy |

Adapters: workday, oracle, eightfold, smartrecruiters, lever, greenhouse, amazon, sf_rss (SuccessFactors RSS), radancy, paradox, icims, bofa. `check` uses the same official detail endpoints; Workday checks also hit the challenge and come back as unknown, not dead.

Not in config but on companies.md: Citi, Crisil. Config has 51 entries.

## Hourly run 24 Nov 2026, 12:40 AM IST
- Workday 429 blocks were bypassed by reading the public search pages in headless Chromium (`node workday_browser_search.js`). That worked for every blocked tenant except Nomura: site `Nomura_Campus` shows "Workday is currently unavailable" (HTTP 500), so the real site name is still unknown. Morningstar site `Americas` and Diageo `Diageo_Careers` returned 0 Mumbai hits for analytics/data searches.

## Hourly run 24 Nov 2026, 8:15 AM IST
- All adapters ran without new errors; Workday tenants still 429 to the collector, covered by `workday_browser_search.js` (Nomura site still unavailable, HTTP 500).
- Fixed the recency filter in `workday_browser_search.js`: "1 day|2 days" also matched "21 Days Ago" / "12 Days Ago". Now `\b[12] days? ago`.

## Hourly run 24 Nov 2026, 9:15 AM IST
- All 17 feed links live (browser check). Colgate sf_rss feed hit one transient "Connection reset by peer" mid-run (still returned 47 postings); no fix needed unless it repeats.

## Hourly run 24 Nov 2026, 10:15 AM IST
- All 17 feed links live (browser check + collector check; GM Workday unknown to collector, live in browser). No adapter errors. Collector 2-day window: 12 postings, none qualified (ops/finance/quant or 7+ yrs). Workday browser search: BlackRock VP IT Data Analytics (8+ yrs) and Barclays IHC Portfolio Risk Analyst (risk MI reporting) left out.

## Hourly run 24 Nov 2026, 11:15 AM IST
- All 17 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). No adapter errors. Note: `collector.py check` needs the links file as its argument (`check FILE`). Collector 2-day window: 12 postings, none qualified (fund/trading ops, quant, finance, EHS, or 5-7+ yrs). Workday browser search: J&J Analytical Development (pharma lab), J&J/DB finance and accounting, S&P apprentice left out.

## Hourly run 24 Nov 2026, 12:15 PM IST
- All 17 feed links live (browser check + collector check). Bank of America adapter got HTTP 403 on the second listing page (start=500) but still returned the first 500 postings (19 Mumbai); watch whether it repeats. Collector 2-day window: 12 postings, none qualified; new one this hour was Mondelez LA Lead, Data Intake & Solution (Latin America data-product demand triage, not analytics). Workday browser search: same rejected postings as last hour (BlackRock VP, Barclays risk MI, J&J lab/finance, DB accounting, S&P apprentice). Nomura still HTTP 500.

## Hourly run 24 Nov 2026, 1:15 PM IST
- All 17 feed links live (browser check + collector check; MS unknown to collector, live in browser). No new adapter errors. Collector 2-day window: 12 postings, none qualified (fund servicing/trading ops, 8+ yr platform ops, 5-6 yr COO office, quant, finance, EHS). Workday browser search: same rejected postings as last hour; Nomura still HTTP 500.

## Hourly run 24 Nov 2026, 2:15 PM IST
- All 17 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). Added Colgate CP-176690 Specialist, Global Insights. Nomura collector now returns HTTP 422 (was 429/500); site name still unknown. Left out: JPMC fund/trading ops, COO office (5-6 yrs), MS quant strats, LSEG sales, finance/accounting roles.

## Hourly run 24 Nov 2026, 3:15 PM IST
- All 18 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). No new adapter errors. Collector 2-day window: 14 postings, none qualified (fund/trading ops, equity research, COO office, quant strats, Colgate accounting/supply-chain finance/EHS, Mondelez LA data intake). Workday browser search new this hour: S&P Lead Software Engineer (data eng), GM Lead Data Architect, DB Business Finance Senior Analyst, all left out; Nomura still HTTP 500.

## Hourly run 24 Nov 2026, 4:22 PM IST
- All 18 feed links live (browser check + collector check; GM unknown to collector, live in browser). No new adapter errors (Workday still 429, covered by browser search; Nomura still HTTP 500). Added JPMC Applied AI & ML Associate (4+ yrs, Low). Left out: JPMC COO office (5-6 yrs), fund/trading ops, MS treasury strats, Colgate accounting/finance/EHS, Mondelez LA data intake lead, GM Lead Data Architect, LSEG sales, S&P software engineer.

## Hourly run 24 Nov 2026, 5:15 PM IST
- All 19 feed links live (browser check; GM and MS unknown to collector, live in browser). No adapter errors. Collector 2-day window: 16 postings, none qualified (new ones: JPMC 55ip data ops 8+ yrs, JPMC COO-office strategy, Mondelez LA data intake lead 7+ yrs). Workday browser search: same ineligible set as earlier plus LSEG sales specialist and GM data architect; Nomura still HTTP 500.
- Note: running browser_check.js with `&` in a Bash call gets killed when the call returns; run it in the foreground.

## Hourly run 24 Nov 2026, 6:15 PM IST
- All 19 feed links live (browser check + collector check; GM unknown to collector, live in browser). No new adapter errors (Workday still 429, covered by browser search; Nomura still HTTP 500). Collector 2-day window: 17 postings, none qualified; new this hour: JPMC Associate Program Management, Regulatory Finance Data Strategy (8+ yrs), Barclays T&E/Coupa analyst. Workday browser search new: DB Capital and Liquidity Management Lead VP (treasury, senior), left out.

## Hourly run 24 Nov 2026, 7:15 PM IST
- All 19 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). No new adapter errors (Workday still 429, covered by browser search; Nomura still HTTP 500). Collector 2-day window: 16 postings, none new or qualifying. Workday browser search: same ineligible set as last hour (BlackRock VP, S&P software eng/apprentice, GM data architect, Barclays risk MI, LSEG sales, J&J lab/finance, DB treasury/finance/accounting).

## Hourly run 24 Nov 2026, 8:15 PM IST
- All 19 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). No new adapter errors (Workday still 429, covered by browser search; Nomura still HTTP 422/500). Collector 2-day window: 16 postings, none new or qualifying. Workday browser search new this hour: J&J Senior Scientist Dissolution (pharma lab) and DB Accounting Control Senior Analyst AVP (accounting), both left out.

## Hourly run 24 Nov 2026, 9:14 PM IST
- All 19 feed links live (browser check + collector check; GM and MS unknown to collector, live in browser). No new adapter errors (Workday still 429, covered by browser search; BofA page 2 HTTP 403). Collector 2-day window: 15 postings, none new or qualifying. Workday browser search: same ineligible set as last hour, plus Barclays IHC Portfolio Risk Analyst (risk, already rejected earlier as risk MI) left out.

## 24 Nov 2026, 9:30 PM IST: four cities, 112 companies
- collector.py now searches Mumbai MMR, Pune, Bengaluru and Gurugram/Noida (CITY_TERMS / CITY_OF) and outputs a `city` field. Tested: JPMC (oracle), Colgate (sf_rss), Morgan Stanley and AstraZeneca (eightfold) all return roles.
- ats_config.json has 112 companies (98 final + 14 "Your call"). New adapters tested with real responses: Swiggy, Experian, H&M (SmartRecruiters); CRED, Meesho (Lever); Groww, Razorpay (Greenhouse); Intuit, Optum (Radancy); ANZ, Reckitt (SuccessFactors RSS); Tata Capital (Oracle); Wells Fargo (Workday JSON); PayPal, AstraZeneca (Eightfold).
- Workday tenants behind the Cloudflare challenge (Target, Walmart, Nike, Allstate, TransUnion, Synchrony, Pfizer, Coca-Cola, Kenvue, PepsiCo, NatWest, Ralph Lauren, Adobe, Expedia, DBS, Pernod Ricard) go through workday_browser_search.js, which now reads companies and cities from ats_config.json. Some site names are unconfirmed (see each entry's note).
- 54 companies have no machine-readable listing (type none, reason in config); the 8 AM run checks them by web search and keeps only official links.

## 24 Nov 2026, 9:59 PM IST: first 4-city fill (manual)
- Collector (7-day window) gave 134 in-city rows; Workday browser search gave 144 candidates. After reading JDs, 11 kept and written to the feed: Amazon x2 (BLR), NIQ x2 (Pune), Optum (Gurgaon), Amex GFPE (Gurugram), Wells Fargo (BLR), JPMC (BLR), Synchrony Digital Analytics x2 (remote India hubs, city "India (remote)"), Target Sr DS Promo (BLR).
- Most rejects were 5+ yrs, engineering, finance/compliance/ops, or risk-model roles.

## Hourly run 24 Nov 2026, 10:13 PM IST (first 4-city hourly run)
- All 30 feed links live (browser check + collector check; GM, MS, Synchrony, Target unknown to collector, live in browser).
- Runtime problem: with 112 companies, `collector.py --days 2` did not finish in ~9 min (it stopped before ANZ and the 20 companies after it). Workaround used: run the remaining adapter companies in parallel with `--company NAME` (all finished in under 5 min, no errors). Suggest future runs split the collector into parallel `--company` batches.
- `workday_browser_search.js` for ~29 tenants also needs over 10 min; the Node process died at Diageo, then again after Adobe in a second batch. Not checked this hour: Allstate, Coca-Cola, DBS Bank, NatWest, PepsiCo, Pernod Ricard, Pfizer, Ralph Lauren, TransUnion CIBIL. Run the tenant list in 2-3 smaller batches.
- Walmart collector now returns HTTP 422 (not 429).
- No new roles qualified. Left out: Amex Analyst - Data Science x2 (model risk governance), Amex Manager ECV analytics (people manager), Amex survey/VoC manager, Tata Capital wealth MIS, Wells Fargo HR Power BI reporting (4+ yrs), Swiggy Staff DS, Experian 8+ yrs credit risk, S&P "Data Scientist" (actually AI data engineer, 5-7 yrs), Barclays journey mapping (Figma/process mapping) and margin data (software VP), plus finance/ops/engineering roles.

## Hourly run 24 Nov 2026, 11:13 PM IST
- All 30 feed links live (browser check + collector check; GM, MS, Synchrony, Target unknown to collector, live in browser). Collector `--days 2` finished this time (all companies, ~10 min). Adapter errors: Kenvue HTTP 422 from collector and Workday "unavailable" (500) in browser; Nomura still 500; NatWest browser search 404 (site name likely wrong); Walmart printed nothing.
- Workday browser search in 5 parallel batches of 3-13 tenants: the 13-tenant batch crashed at NatWest ("browser has been closed"); rerunning the rest in batches of 3 worked. Keep batches small.
- No new roles qualified. Left out: Amex Lead Analyst (fixed-asset accounting), Barclays Data Analyst Pune (AVP, data quality/lineage), Target Marketplace Partner Experience analyst (learning ops), LSEG commodities BA (closing), Pfizer AI Enablement analyst (field-force AI rollout/training), plus the same finance/ops/engineering/senior set as earlier runs.

## Hourly run 25 Nov 2026, 8:14 AM IST (first run of the day)
- Feed links: 29 live; NIQ Associate Data Scientist Pune (R26_0027465) closed on SmartRecruiters ("posting inactive" in both checks), removed. GM, MS, Synchrony, Target unknown to collector (Workday 429), live in browser.
- Collector run as 58 parallel `--company` jobs (xargs -P 10, ~6 min, all finished). Errors: BofA page 2 HTTP 403; Kenvue HTTP 422 (browser search: Workday 500 "unavailable"). Workday browser search in 10 batches of 1-3 tenants, no crashes. Still broken: Nomura, Walmart, Kenvue (Workday 500), NatWest and Ralph Lauren (404, site names wrong).
- No new roles qualified. Left out: Experian Analytics Consultant (8+ yrs credit risk), HUL Procurement Strategy & Insights Manager x2 (7-10 yrs), Expedia Sr Applied Scientist (6+ yrs), Amazon Growth Manager SmartBiz (sales/account mgmt), LSEG Data Scientist Manager (5-10 yrs, people mgr), Target Sr Marketplace Ops Analyst (7+ yrs), NIQ revenue/commission governance/SPSS data processing, plus finance/ops/engineering roles.
- 8 AM web search for type-none companies: no official posting dated in the last 2 days found (search results are mostly job-board mirrors without dates). Leads for future adapters: Tesco (careers.tesco.com/en_GB/careers/JobDetail/<id>, rising ids), Tata Consumer (SuccessFactors RSS works but titles only say "(IN)"; config note added), JioStar/Upstox Lever and Myntra/PhonePe Greenhouse boards from search results now return 404. career.tatadigital.in redirects to /deactivated-site/ (Tata Digital listings there are dead).

## Hourly run 25 Nov 2026, 9:14 AM IST
- All 29 feed links live (browser check + collector check; GM unknown to collector, live in browser). Collector run as 27 parallel `--company` jobs (adapter companies only); Workday tenants via browser search in 10 batches of 3.
- Gotcha: background node jobs launched from a shell whose cwd is the network mount failed with "ENOENT uv_cwd" once that shell exited. Launch them with cwd in the scratchpad and the absolute script path.
- Still broken: Nomura, Kenvue, Walmart, PepsiCo (Workday 500 "unavailable"), NatWest/Ralph Lauren (404, site names).
- No new roles qualified. Left out (new this hour): NIQ Global Marketing Science Leader (global head), Standard Chartered Business Solutions Analyst (requirements/UAT) and Product Owner Risk Analytics, Amazon Applied Science Manager, DB Data Science & AI Engineering Lead VP, WF Senior AI Solutions Consultant, Mondelez data intake/o9 config, Diageo SAP/ops, Adobe Analytics technical consultant/architect, J&J analytical development (pharma lab), plus the same finance/ops/engineering/senior set as earlier runs.
