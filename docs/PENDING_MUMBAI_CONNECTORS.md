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
