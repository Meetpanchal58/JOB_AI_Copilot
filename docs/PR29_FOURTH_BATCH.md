# PR #29 fourth validation pass

The task's current, enforced Cloud allowlist included [all 94 validation hosts](PR29_VALIDATION_HOSTS.txt). Direct HTTPS requests to each host's robots URL returned HTTP responses without a proxy CONNECT denial. Several employer origins returned restrictions or redirects that still affect collection.

## Bayer

The existing Workday adapter now reads the official Bayer board using its `country` facet. A full India traversal matched the advertised total of 31 distinct requisitions. The seven-day collector inspected 20 listing rows before reaching older postings and retained three open jobs with Thane among their official detail locations. Two also list Bangalore. The detail API supplied the descriptions and dates, and all three public Workday detail links returned HTTP 200.

| Requisition | Posted | Location |
| --- | --- | --- |
| JR10002398 | December 3, 2026 | Bangalore and Thane |
| JR10002397 | December 3, 2026 | Bangalore and Thane |
| JR10002357 | December 1, 2026 | Thane |

## Remaining employers

These observations update the [previous triage](PR29_THIRD_BATCH.md#pending-employers). A reachable career entry does not establish complete automated coverage.

| Employer | Observation |
| --- | --- |
| Upstox | The employer API returned 58 records, seven flagged for the public careers page and six of those labeled Mumbai. The API exposes creation and update timestamps. The official Darwinbox detail origin redirects its robots request to login, so detail and application validation remain blocked. |
| Worldline | The Mumbai search page loads. Its client identifies a same-origin search API excluded by robots.txt. The sitemap remains insufficient to establish a Mumbai zero. |
| Bharti Airtel | The corporate careers entry redirects. The Darwinbox robots URL redirects outside the policy path. |
| Marks & Spencer | The India help page loads and links the joint venture's Darwinbox board. The tenant's robots URL redirects outside the policy path. |
| HDFC Bank | The company robots URL returns 403, and the RippleHire robots URL redirects outside the policy path. |
| Axis Bank | The RippleHire robots URL redirects outside the policy path. |
| Marico | The Sense origin returned HTML for robots.txt. |
| Sony Pictures Networks India | The openings page returned 200. The embedded board still lacks a validated collection route. |
| UBS | The corporate careers page returned 200. The BrassRing origin returned 403 at its root. |
| Netflix | The official Mumbai-filtered page returned 200. The Eightfold careers route redirects, and a permitted complete inventory remains unverified. |
| Flipkart | The official jobs origin's robots redirect leaves the canonical policy path. |
| Reliance Retail | The group search returned 200. The Retail-specific board returned HTML for robots.txt. |
| ICICI Prudential Life | iSmartHire's robots redirect leaves the canonical policy path. |
| Media.net | The careers page publishes department counts and links to server-rendered department pages. Seven sampled listings had no explicit Mumbai-area location or posting date in their detail HTML. |
| ICICI Bank | The careers robots URL redirects outside the policy path. |
| Bajaj Allianz | The General Insurance board returned 200. A source that covers both General and Life with verified dates remains pending. |
| Google | The allowed Mumbai entry and two public details returned 200. The linked next page is excluded by robots.txt. The sampled details did not expose a publication date. |
| IndiGo | The careers origin returned 403 for robots.txt. |
| L&T Finance | The careers entry returned 200. The previous restriction on the parent openings route still blocks a validated inventory. |
| Tata Digital | The corporate careers page returned 200. A dedicated active jobs inventory remains unverified. |
| Urban Company | The jobs origin returned HTML for robots.txt. |
| Aon | The jobs origin returned 403 for robots.txt. |
| McKinsey & Company | The careers search page returned 200. The inventory gateway returned 403 for robots.txt. |
| Microsoft | The careers robots request redirects outside its canonical policy path. |
| National Stock Exchange | The official jobs page explicitly reported zero active vacancies. |
| Schneider Electric | The careers origin returned 403 for robots.txt. |
| Purplle | The corporate careers page returned 200. A permitted inventory on the linked ATS remains unverified. |
| Bloomberg | The careers page returned HTTP 403. |
| BookMyShow | The careers page returned 200. A complete public inventory remains unverified. |

## Marsh McLennan

The [official global sitemap](https://careers.marsh.com/global/en/sitemap_index.xml) referenced four files with 1,926 job entries and 1,400 distinct job URLs. Four distinct URLs explicitly included Mumbai in the slug. The first-party details confirmed open Oliver Wyman roles with requisition IDs and Mumbai among their locations. Three were outside the seven-day window. Requisition R_374601, Recruiter for Actuarial, was dated December 3. The global sitemap exceeds the collector's existing 250-detail limit. Location filtering by URL slug would miss jobs that list Mumbai only on the detail page. The four records are portal evidence and remain outside the Workday-index fallback.

## Fallback and staging results

A fresh run of the existing Apify fallback against all 28 Workday employers blocked in the previous staging snapshot accepted 48 Unverified listings across 14 employers. The previous snapshot had 39 across 12 for that cohort. The fresh results included Baker Hughes and Russell Investments, plus additional listings at General Mills, LSEG and PwC. Marsh produced zero eligible Workday-index rows.

All 285 repository tests passed using system Chromium. The full Cloud Run staging execution `job-ai-feed-refresh-staging-bwr8l` published successfully to the staging feed bucket. Configured coverage rose from 104 to 105 and pending employers decreased from 30 to 29. Staging returned HTTP 429 on Bayer's robots request and its Apify query accepted zero Bayer rows. The number of successful native sources stayed at 60, and staging retained the same 39 Unverified fallback listings across 12 employers. The three Bayer roles were verified in the task environment and did not appear in the staging publication.
