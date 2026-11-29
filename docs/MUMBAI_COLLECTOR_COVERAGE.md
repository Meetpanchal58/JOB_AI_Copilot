# Mumbai collector coverage and verified fallbacks

Comparison against main after PR #18 (commit `1aa1886`). Live checks ran on 29 November 2026. All 93 shortlisted employers remain in the registry. **80 have a configured collector before and after this change. Zero previously unconfigured employers were promoted. Three existing Workday collectors gained a verified independent fallback.** The other 13 remain direct links in Collection Health.

## Verified alternatives

The primary Workday endpoints were checked live before enabling fallbacks. Workday returned successful inventories for all eight historically restricted tenants in the table below. The fallback validation exercised the normal collector with an injected primary HTTP 429 and made real requests only to the alternative. The date windows are seven days for the refresh check and 60 days to verify older details. A count of zero retained in seven days can coexist with a functioning source.

| Employer | Preferred ATS | Verified alternative | Seven-day fallback result |
|---|---|---|---|
| BlackRock | [Workday BlackRock_Professional](https://blackrock.wd1.myworkdayjobs.com/BlackRock_Professional) | [Radancy Mumbai listing](https://careers.blackrock.com/location/mumbai-jobs/45831/1269750-1264418-1275339/4), with permitted paginated detail pages and JobPosting JSON-LD | 26 listings across three pages, 6 retained. JSON-LD requisition IDs reconcile to the employer’s linked Workday apply URLs. |
| Johnson & Johnson | [Workday JJ](https://jj.wd5.myworkdayjobs.com/JJ) | [Employer job XML feed](https://www.careers.jnj.com/en/jobs/xml/?rss=true), advertised on the [public careers board](https://www.careers.jnj.com/en/jobs/) | 1,538 unique listings, 9 retained. Identical repeats are collapsed. The Workday requisition ID matches the official detail URL. |
| Kenvue | [Workday kenvue](https://kenvue.wd5.myworkdayjobs.com/kenvue) | [Employer India listing](https://jobs.kenvue.com/?filter%5Bcountry%5D%5B0%5D=India), with structured records and detail JSON-LD | All 5 India listings read, 2 in Mumbai and 0 retained within seven days. Both Mumbai details were extracted in the wider check with the same requisition IDs and application URLs as Workday. |

Kenvue’s [sitemap index](https://jobs.kenvue.com/sitemap.xml) links an [English job sitemap](https://jobs.kenvue.com/sitemap-c9569256-en.xml). Two Mumbai pages in that inventory returned titles, locations, dates, descriptions and their mirror IDs as JSON-LD. The configured runtime fallback uses the India listing rather than crawling the global sitemap because that listing supplies the stable Workday IDs and requires fewer requests. Kenvue’s server-rendered state exposes only its first page. If the inventory outgrows that page, the collector returns the observed rows as partial coverage.

## Discovery and operation

- robots.txt requests are paced in the host's rate group, so the 38 Workday tenants (one Cloudflare zone) no longer fetch their policies back to back with the guarded request. An HTTP 429 on robots.txt is waited out from the same challenge budget as other Workday requests. The refresh job keeps fetched policies in `robots-cache.json` in the feed bucket: a copy under 24 hours old is reused without a request, and an older copy (up to 7 days) is used only when the live file is unreachable (HTTP 429, 5xx or a network error), as RFC 9309 section 2.4 allows. HTTP 401/403/406, HTML or login redirects still stop collection.
- Robots policy is checked for each request. Specific allow and disallow rules can distinguish a career search, sitemap, and job detail on the same origin. An unavailable policy, an explicit denial, or a challenge still stops access to the affected resource.
- Discovery follows reviewed employer links, robots-advertised sitemaps, job sitemap indexes, and permitted detail pages. It recognizes Workday, Oracle Recruiting Cloud, Greenhouse, Lever, and SmartRecruiters, and reports additional ATS signatures such as iCIMS, SuccessFactors, RippleHire, Sense, and BrassRing. ATS listing and detail samples are review evidence. They do not enable a runtime source before its inventory and employer scope are validated.
- The reusable `sitemap_jsonld` connector accepts a reviewed HTTPS sitemap URL, host and job-path pattern. An optional sitemap-path pattern limits index traversal. Each detail is checked independently, and the record uses `datePosted`, never the sitemap's `lastmod`, as the publication date. Sitemap and detail limits bound requests per refresh. No shortlisted employer uses the sitemap connector by default in this PR.
- Runtime `fallbacks` entries are reviewed and marked `verified: true` in the registry. The collector switches only if the primary was restricted before returning any listings. The same origin is considered only for a readable policy’s explicit path exclusion and still receives a path check on every request. Successful fallback runs identify `active_source` and preserve `primary_error` in collection metadata. Partial inventories and fallback closures do not close existing jobs.

## Company-by-company status

“Configured” identifies a registry entry with an adapter. It does not certify a fresh live run for every company. “Same configuration” means no separate live recheck was performed for this comparison. The targeted Workday results show `listed / retained` for the seven-day scope.

| Employer | Before | After |
|---|---|---|
| Abbott | `phenom` configured | Same configuration. |
| Adobe | `phenom` configured | Same configuration. |
| Aditya Birla Capital | `peoplestrong` configured | Same configuration. |
| Amazon | `amazon` configured | Same configuration. |
| American Express | `oracle` configured | Same configuration. |
| Aon | Link only | Link only. The supplied portal robots.txt returned HTTP 403. |
| Apollo Global Management | `workday` configured | Same configuration. |
| Ares Management | `workday` configured | Same configuration. |
| Asian Paints | `sf_rss` configured | Same configuration. |
| Atlassian | `atlassian` configured | Same configuration. |
| Axis Bank | Link only | Link only. The RippleHire robots route redirects to authorization. |
| Baker Hughes | `workday` configured | Same configuration. |
| Bank of America | `bofa` configured | Same configuration. |
| Barclays | `radancy` configured | Same configuration. |
| BlackRock | `workday` configured; live ok, 20 / 2 | Same Workday primary; see verified fallback above. |
| BNP Paribas | `bnp_paribas` configured | Same configuration. |
| Boston Consulting Group (BCG X) | `phenom` configured | Same configuration. |
| Citi | `citi_mumbai` configured | Same configuration. |
| Colgate-Palmolive | `sf_rss` configured | Same configuration. |
| CRISIL | `crisil` configured | Same configuration. |
| DBS Bank | `workday` configured; live ok, 120 / 5 | Same primary. No independent alternative was verified in this check. |
| Deloitte | `sf_rss` configured | Same configuration. |
| Deutsche Bank | `workday` configured | Same configuration. |
| DHL Group | `phenom` configured | Same configuration. |
| Dun & Bradstreet | `lever` configured | Same configuration. |
| Equifax | `equifax` configured | Same configuration. |
| Experian | `smartrecruiters` configured | Same configuration. |
| FedEx | `paradox` configured | Same configuration. |
| FIS | `phenom` configured | Same configuration. |
| Fiserv | `phenom` configured | Same configuration. |
| General Mills | `workday` configured; live ok, 20 / 15 | Same primary. No independent alternative was verified in this check. |
| Godrej Consumer Products | `phenom` configured | Same configuration. |
| Goldman Sachs | `oracle` configured | Same configuration. |
| Google | Link only | Link only. 2026-11-26: google.com robots.txt disallows /about/careers/applications/jobs/results; not collected automatically. |
| HDFC Bank | Link only | Link only. The corporate robots URL returned HTTP 403 and the RippleHire robots route redirects to authorization. |
| HDFC Life | `hdfc_life` configured | Same configuration. |
| HERE Technologies | `icims` configured | Same configuration. |
| Hindustan Unilever | `radancy` configured | Same configuration. |
| HSBC | `sf_rss` configured | Same configuration. |
| ICICI Bank | Link only | Link only. The robots URL redirects outside the canonical policy URL on both the current and previous ICICI careers domains. |
| ICICI Lombard | `peoplestrong` configured | Same configuration. |
| IDFC First Bank | `phenom` configured | Same configuration. |
| IQVIA | `workday` configured | Same configuration. |
| ISS STOXX | `workday` configured | Same configuration. |
| JioStar | `workday` configured | Same configuration. |
| Johnson & Johnson | `workday` configured; live ok, 13 / 6 | Same Workday primary; see verified fallback above. |
| JPMorgan Chase | `oracle` configured | Same configuration. |
| Kantar | `workday` configured | Same configuration. |
| Kenvue | `workday` configured; live ok, 8 / 0 | Same Workday primary; see verified fallback above. |
| Kotak Mahindra Bank | `oracle` configured | Same configuration. |
| L'Oréal | `radancy` configured | Same configuration. |
| LSEG | `workday` configured; live ok, 40 / 2 | Same primary. No independent alternative was verified in this check. |
| M&G Global Services | `workday` configured | Same configuration. |
| Maersk | `workday` configured | Same configuration. |
| Mahindra & Mahindra | `sf_rss` configured | Same configuration. |
| Marico | Link only | Link only. The Sense careers host robots URL returned HTML instead of a robots policy. |
| Marsh McLennan | `workday` configured | Same configuration. |
| Mastercard | `phenom` configured | Same configuration. |
| McKinsey & Company (QuantumBlack) | Link only | Link only. The careers page loads inventory from gateway.mckinsey.com, whose robots URL returned HTTP 403. |
| Microsoft | Link only | Link only. The original robots URL redirects outside its canonical policy URL. The replacement application site excludes its careers route. |
| Mondelez International | `workday` configured | Same configuration. |
| Moody's / ICRA | `radancy` configured | Same configuration. |
| Morgan Stanley | `workday` configured | Same configuration. |
| Morningstar | `workday` configured | Same configuration. |
| MSCI | `icims` configured | Same configuration. |
| National Stock Exchange (NSE) | Link only | Link only. The official Jobs@NSE page reports zero active vacancies and provides a general recruiting email. No structured listing format was available to validate. |
| NielsenIQ | `smartrecruiters` configured | Same configuration. |
| Nomura | `sf_rss` configured | Same configuration. |
| Novartis | `novartis` configured | Same configuration. |
| NPCI | `npci` configured | Same configuration. |
| Nykaa | `skima` configured | Same configuration. |
| Pfizer | `workday` configured; live ok, 29 / 3 | Same primary. No independent alternative was verified in this check. |
| Procter & Gamble | `phenom` configured | Same configuration. |
| PwC | `workday` configured | Same configuration. |
| Reliance Retail | Link only | Link only. The group portal lists roles outside Retail and links a dedicated Retail board whose robots URL did not return a policy. A retailer-specific public inventory remains unverified. |
| RELX / LexisNexis | `workday` configured | Same configuration. |
| Roche | `phenom` configured | Same configuration. |
| S&P Global | `workday` configured | Same configuration. |
| Schneider Electric | Link only | Link only. The supplied portal robots.txt returned HTTP 403. |
| ServiceNow | `servicenow` configured | Same configuration. |
| Siemens | `avature` configured | Same configuration. |
| Sony Pictures Networks India | Link only | Link only. The supplied careers page embeds the Sense careers board, whose robots URL did not return a policy. |
| Spotify | `lever` configured | Same configuration. |
| Standard Chartered | `sf_rss` configured | Same configuration. |
| Tata AIG | `sf_rss` configured | Same configuration. |
| Tata Capital | `oracle` configured | Same configuration. |
| Tata Consumer Products | `sf_rss` configured | Same configuration. |
| TIAA | `workday` configured | Same configuration. |
| Trafigura | `workday` configured | Same configuration. |
| TransUnion CIBIL | `workday` configured | Same configuration. |
| UBS | Link only | Link only. The employer-linked BrassRing board requires a session-bound search. No public inventory endpoint was verified. |
| Visa | `workday` configured; live ok, 20 / 0 | Same primary. No independent alternative was verified in this check. |
| WTW | `wtw` configured | Same configuration. |

## Additional blockers observed during discovery

- Google’s supplied careers search and its advertised sitemap were both disallowed for this collector.
- The McKinsey corporate sitemap was readable and contained no job detail URLs. Its careers page points to a listing gateway whose robots request returned HTTP 403.
- The LSEG, General Mills and Pfizer employer pages pointed back to the existing Workday tenants in their reviewed links. Visa’s employer page redirected to its existing Workday tenant. The SmartRecruiters API path tested for Visa was disallowed and produced no approved mapping.
- The DBS careers portal linked the existing ATS and exposed general corporate sitemaps. No independent DBS recruiting inventory was verified.
- NSE’s official Jobs@NSE page continued to report zero active vacancies. A readable corporate sitemap did not provide a job listing format.
