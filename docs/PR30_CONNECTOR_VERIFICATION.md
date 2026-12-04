# Mumbai connector and Workday fallback verification

The December 4 follow-up reviewed the 28 entries awaiting connectors in PR #30. Two now collect jobs, bringing the registry to 108 configured sources, including the NSE vacancy monitor. The table records the next missing piece for each remaining employer. A successful careers-page response can be a corporate landing page or a frontend shell.

## Live collector results

| Employer | Official inventory | Mumbai | Kept | Verification |
| --- | ---: | ---: | ---: | --- |
| Upstox | 7 | 6 | 6 | The public careers page embeds active requisitions and its client provides the Darwinbox application route. All six roles have unknown publication dates. Automated access to the application host remains restricted. |
| BookMyShow | 23 | 20 | 9 | The employer API returned all 23 advertised rows. The collector matched posting IDs and read publication dates on the linked Trakstar pages. All nine retained jobs were inside the seven-day window. |

BookMyShow's public inventory API ignored test offset and limit parameters. The connector checks the advertised total against the response and reports an incomplete inventory if a future response exceeds the public snapshot.

## Employers still awaiting connectors

| Employer | Open issue |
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
| Bajaj Allianz (General & Life) | The public board covers General Insurance only. Original posting dates and an official Life Insurance inventory remain unverified. |
| Google | 2026-11-26: google.com robots.txt disallows /about/careers/applications/jobs/results; not collected automatically. |
| ICICI Prudential Life | The iSmartHire lead covers frontline sales and redirects robots.txt outside the policy path. |
| IndiGo | The official careers origin returns HTTP 403 for robots.txt. |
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
| Worldline | The official Mumbai search depends on an API excluded by robots.txt. The public sitemap cannot confirm a complete Mumbai inventory. |
| Netflix | The official Mumbai page loads. The linked Eightfold inventory returned HTTP 403. |

## Workday fallback

The [PR #29 staging report](PR29_BULK_RECOVERY.md#configured-workday-cohort) documents an authenticated cold run for 29 blocked Workday employers. It accepted 39 listings across 12 employers. The warm run reused all 29 company cache entries and accepted the same 39 listings. The remaining employers in that run yielded zero eligible rows.

The [fallback tests](../tests/integration/test_apify_workday.py) exercise the collector's blocked and partial paths with a mocked Actor, including batches, cache reuse and expiry, suppression of duplicate native postings, and the Unverified marker. The current Cloud environment has neither an Apify token nor a GCP application identity. The live Actor runs endpoint returned HTTP 401 without credentials, so the authenticated staging run could not be repeated here.
