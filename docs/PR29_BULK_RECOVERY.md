# PR #29 bulk recovery

The baseline was 105 configured sources and 29 pending employers. The previous staging publication had 60 successful native sources, 35 blocked sources, three failed sources and one partial source. The task's 94 validation hosts were accessible. Further probes distinguish Cloud transport failures from employer policy and data failures.

## Pending connectors

All 29 career entries were rechecked. Each group below records the remaining evidence required before enabling its sources. The [preceding employer audit](PR29_FOURTH_BATCH.md#remaining-employers) contains individual portal results.

| ATS or source | Employers | Result |
| --- | --- | --- |
| Darwinbox | Upstox, Bharti Airtel, Marks & Spencer | All three tenant robots URLs redirect outside the canonical policy URL. Upstox's employer API supplies six public Mumbai openings, with creation and update timestamps. Its tenant still blocks verification of official details and the application route. |
| RippleHire | HDFC Bank, Axis Bank | Both recruiting tenant robots URLs redirect outside the canonical path. HDFC's corporate careers robots URL returned 403 as well. |
| Sense | Marico, Sony Pictures Networks India | Both recruiting hosts return HTML for robots.txt. Sony's official openings page links the Sense script directly. The Sony tenant was checked in staging because the task allowlist excludes it. |
| BrassRing and Eightfold | UBS, Netflix | Both company careers pages load. The UBS ATS root returned 403, while the Netflix ATS careers route redirects. A complete permitted inventory remains unverified for both. |
| SAP and iSmartHire | Worldline, Reliance Retail, ICICI Prudential Life | Worldline excludes the search API; Reliance's dedicated Retail board returns HTML for robots.txt; ICICI Prudential's recruiting policy redirects. |
| First-party pages with incomplete inventory | Media.net, Bajaj Allianz, Tata Digital, Purplle, BookMyShow | Media.net's details lack explicit Mumbai location and posting dates. Bajaj's reachable board covers General alone. Tata Digital lacks a verified dedicated board. Purplle's first-party page presents selected email application links. BookMyShow's linked listing page has an empty structured item list and no explicit vacancy count; its linked client CDN is outside the task allowlist. |
| First-party navigation and policy | Google, Flipkart, ICICI Bank, IndiGo, L&T Finance, Urban Company, Aon, McKinsey & Company, Microsoft, Schneider Electric, Bloomberg | Google excludes the linked next page. Flipkart, ICICI Bank and Microsoft redirect robots outside the policy path. IndiGo, Aon and Schneider Electric return 403 for robots.txt. L&T Finance restricts the parent openings route. Urban Company returns HTML for robots.txt. McKinsey's inventory gateway returns 403 for robots.txt and Bloomberg's openings page returns 403. |
| Explicit zero | National Stock Exchange | The official careers page again reported zero active vacancies. NSE remains on the watchlist. |

## Configured Workday cohort

The staging Apify cache was backed up and initialized empty with a generation check. Both test runs used the isolated staging job and feed bucket. Cold run `job-ai-feed-refresh-staging-mj5wd` processed all 29 blocked Workday employers and accepted 39 listings across 12 employers. The warm run `job-ai-feed-refresh-staging-5gd5h` recorded 29 cache hits and accepted the same 39 rows. The published feed contained 37 Unverified rows across 12 employers in each run, including 30 dated inside the seven-day window. The persisted feed includes earlier records and preserves native verification on matching jobs.

The earlier task-environment recheck used a cutoff one calendar day earlier than staging. Its nine additional Apify rows were all dated November 26. The comparison at the staging cutoff is 39 accepted rows in both cases.

The cold Actor datasets yielded one alternate board path, `crm_experienced_careers_site` for PwC. The candidate contained a Mumbai location and an in-window date. Its public page returned 200, but the detail API returned 403 and the configured official board link is a different path. Independent board and application corroboration remains pending. The existing Workday scope remains in force. Marsh produced zero eligible Workday-index matches. Its public sitemap already yielded the dated Mumbai lead recorded in the preceding audit, but lacks a verified Mumbai-complete inventory.

## Other configured sources

| Employer | Result |
| --- | --- |
| ServiceNow | The official XML feed uses both numeric and `jbr` requisition IDs. The updated adapter checks that the ID matches its official URL. A staging probe parsed 930 listings and verified two recent Mumbai links with HTTP 200. |
| Angel One | The MyNextHire request returned HTTP 200 with a null requisition list. Both the newer employer-linked MyNextHire page and the legacy embed returned 200 without an explicit zero-vacancy marker. |
| Equifax | The old URL redirects to the new Mumbai location page. Its View All Jobs link leads to the official filtered search. Page one contained the advertised 11 distinct jobs and page two contained zero. The updated adapter checks the search count, pagination, and requisition IDs against the official details. |
| PhonePe | The official careers client fetches a single snapshot. The snapshot contains 1,000 rows and advertises 1,000, with no continuation field. The source remains partial. |
| Cargill | The employer's Mumbai inventory passed a task-environment traversal with one listing and zero in-window matches. Staging retained the existing host cooldown. |
| Tata AIG | The existing adapter retained two jobs in the task environment. Staging's robots request returned 406. |
| BNP Paribas | The full employer India adapter traversed 389 listings and retained 129 in the task environment. Staging retained the existing host cooldown. |
| JPMorganChase | Oracle robots returned 403. The alternate corporate careers host is outside the task allowlist. |
| Experian | The careers origin redirects at the root and excludes the branded search route. |
| Nielsen | The configured SmartRecruiters postings route is excluded by robots.txt; the branded route's robots redirects outside its policy path. |

## Final staging comparison

The first full refresh, `job-ai-feed-refresh-staging-6qqj5`, verified the ServiceNow change. The final full refresh, `job-ai-feed-refresh-staging-r4bzx`, used the runtime files from `fceb9e0` and published both recoveries. Configuration remained at 105 enabled sources and 29 pending. Equifax and ServiceNow moved from failed to successful and published 11 and two in-window Mumbai jobs respectively. Bank of America moved from successful to blocked after its inventory endpoint returned 403 during the warm run. Successful native sources rose from 60 to 61. The final feed published 37 Unverified rows across 12 employers, including 30 within the staging seven-day window. The final source counts were 36 blocked, one failed and one partial.

All 287 repository tests passed locally. All Cloud Run writes in this pass targeted the staging job, image repository and feed bucket.
