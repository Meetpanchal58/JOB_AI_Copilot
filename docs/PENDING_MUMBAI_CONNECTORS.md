# Mumbai connector follow-up

PR #30 had 108 configured sources, 26 pending employers, eight disabled employers and one exclusion in the 143-company watchlist. This change provides two additional sources with limited coverage. There are now 110 registry entries with a source, including the NSE monitor and the two scoped sources below, and 24 entries without one.

| Employer | Live collector result | Coverage limit |
| --- | --- | --- |
| Bajaj Allianz (General & Life) | The official Zwayam tenant for Bajaj General Insurance paginated through 45 Mumbai-area openings. Publication dates are unknown. | Life Insurance uses a separate recruiting inventory and remains pending. |
| Worldline | The official public sitemap contained 201 URLs. None named a Mumbai-area primary city. A separate probe read 178 eligible root-route details and found no Mumbai-area location. A sample official detail confirmed the job permalink redirect, request ID, posting date and location format. | The public sitemap only supplies a primary city. The dynamic search API remains excluded by robots.txt, so postings under another primary city with Mumbai as an alternate workplace may be missed. |

## Remaining blockers

The registry's pending entries record the current employer-specific blocker. On this pass the explicit Reliance Retail openings endpoint was still blocked by the tenant returning HTML for robots.txt, Aon's India search still returned a robots HTTP 403, and the alternative Urban Company HireZ listing did not establish employer-linked inventory coverage. The L&T Finance AI Labs page reused the same application link for two different titles. The official Media.net department page loaded, but the WordPress API probe returned 404 and the previous location and date gaps remain. Purplle's individual titles and role-specific email links are in an HTML comment on the legacy career page, leaving the visible general contact rather than a current job inventory.

| Employer | Missing source or evidence |
| --- | --- |
| Reliance Retail (JioMart, Ajio) | The group portal lists roles outside Retail and links a dedicated Retail board whose robots URL did not return a policy. A retailer-specific public inventory remains unverified. |
| Media.net | Public department pages expose openings. Sampled details lack explicit Mumbai locations and publication dates. |
| UBS | The employer-linked BrassRing board requires a session-bound search. No public inventory endpoint was verified. |
| HDFC Bank | The corporate robots URL returned HTTP 403 and the RippleHire robots route redirects to authorization. |
| ICICI Bank | The robots URL redirects outside the canonical policy URL on both the current and previous ICICI careers domains. |
| Axis Bank | The RippleHire robots route redirects to authorization. |
| Marico | The Sense careers host robots URL returned HTML instead of a robots policy. |
| Bharti Airtel | The employer-linked Darwinbox tenant redirects robots.txt outside the policy path. |
| Flipkart | The official jobs origin redirects robots.txt. The reviewed HirePro route covers campus hiring only. |
| Google | 2026-11-26: google.com robots.txt disallows /about/careers/applications/jobs/results; not collected automatically. |
| ICICI Prudential Life | The iSmartHire lead covers frontline sales and redirects robots.txt outside the policy path. |
| IndiGo | The official careers origin returns HTTP 403 for robots.txt. An alternate IndiGo-branded Param board reports zero jobs. Its relationship to the current primary job inventory is unverified. |
| L&T Finance | The parent openings route is excluded by robots.txt. The AI Labs board covers a different employer scope. |
| Marks & Spencer | The India help page links the joint venture's Darwinbox board. The tenant redirects robots.txt outside the policy path. |
| Tata Digital (Tata Neu) | The corporate careers page loads, but the dedicated jobs tenant was inactive and the group listing returned HTTP 403. |
| Urban Company | The jobs origin returns HTML for robots.txt. Ownership and completeness of the alternate inventory remain unverified. |
| Aon | The supplied portal robots.txt returned HTTP 403. |
| McKinsey & Company (QuantumBlack) | The careers page loads inventory from gateway.mckinsey.com, whose robots URL returned HTTP 403. |
| Microsoft | The original robots URL redirects outside its canonical policy URL. The replacement application site excludes its careers route. |
| Schneider Electric | The supplied portal robots.txt returned HTTP 403. |
| Sony Pictures Networks India | The supplied careers page embeds the Sense careers board, whose robots URL did not return a policy. |
| Purplle | The official page shows selected email application links. The linked ATS redirects robots.txt outside the policy path. |
| Bloomberg | The official openings page returned HTTP 403. A permitted public Mumbai inventory remains unverified. |
| Netflix | The official Mumbai page loads. The linked Eightfold inventory returned HTTP 403. |

## Workday fallback

The [earlier authenticated staging run](PR29_BULK_RECOVERY.md#configured-workday-cohort) sent all 29 eligible blocked Workday employers to the fallback and accepted 39 listings from 12 employers. The other 17 had zero eligible results. The latest connector work does not establish that all native Workday boards are reachable. The new sources use their employers' public data.

## Next follow-up

Google's official Mumbai search advertised 38 matches. The first page supplied 20 distinct jobs, including five that named Mumbai as an alternate location. The live collector confirmed each job on its official detail page and retained all 20 with unknown publication dates. The robots policy excludes the next page, so the collector reports partial coverage. This brings the watchlist to 111 entries with a source and 23 pending, in addition to eight disabled and one excluded.

A December 4 transport recheck of the 23 remaining registry URLs found eleven robots-policy failures, one origin HTTP 403, one redirect and ten HTTP 200 responses. A landing-page success does not establish inventory access. The Reliance group portal's Retail functional-area search returned no recognized job rows with or without a Mumbai filter. The dedicated board remains restricted. Media.net exposed seven role details across twelve department pages, four explicitly outside Mumbai and three without a location. McKinsey's India landing page links back to the restricted inventory and its corporate sitemap contains no job-detail URLs. The legacy Netflix and Microsoft search APIs tested returned HTTP 404. Airtel's new careers frontend sends its Jobs and Explore Opportunities links to the same Darwinbox tenant, whose robots URL redirects to sign-in.

## Batch triage and Workday recovery

Run pending portal access checks across hosts in one read-only pass:

```sh
python collector/portal_probe.py --pending --workers 8
```

The December 4 run checked all 23 pending employers. Eleven returned a policy restriction before the listing request, one returned HTTP 403, one returned a redirect, and ten returned HTTP 200. None of those ten entry pages included embedded JobPosting records. A successful page request still requires a verified inventory before enabling the source.

Run several named sources together through the normal collector:

```sh
python collector/collector.py --days 7 --workers 8 \
  --company 'Marsh McLennan' --company Upstox --company Google --status /tmp/source-status.json
```

The collector keeps the existing rate limits and shared Workday scheduling lane. The verified alternate Marsh recruiting widget brings a first-party path for Mumbai-area jobs when its Workday board is blocked. It reconciled 22 location-filtered listings and kept five with dates inside the seven-day window.

The Apify supplement now retains usable rows from a capped parent batch if a split query fails. Incomplete responses are retried on later runs instead of becoming 24-hour cache hits. Eligible Workday sources report missing credentials explicitly. Timeout and HTTP 5xx native failures can use the same supplement. A fresh authenticated run remains unavailable in the current Cloud environment because it has neither Apify credentials nor a Google Cloud staging identity.

PwC’s public Workday board identifies the lowercase path as the same canonical Global Experienced Careers board. Two lowercase Mumbai posting URLs returned HTTP 200. The fallback accepts this exact alias and preserves identifiers such as `DB_007244-1`. The separately named CRM board is outside this match.
