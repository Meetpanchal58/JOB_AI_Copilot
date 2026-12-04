# Employer recovery pass

Scope is the Mumbai analytics shortlist reviewed on December 4. A recovery requires an official listing route with a validated inventory and application links, or a matching row from the existing Workday fallback. An indexed row remains Unverified until an employer source corroborates it. A currently empty source stays configured when its inventory is verified.

## Priority employers checked

| Employer | Current result |
| --- | --- |
| BookMyShow | The listing API was reachable in the task environment but returned 403 in Cloud Run staging. The task environment rejected CONNECT for the employer-linked Trakstar host. The employer-linked Trakstar page exposed job cards in one staging check and none in a repeat. Its complete inventory and stable detail access remain unverified. |
| Kantar | Added its employer-hosted public careers feed as an alternate for a native Workday restriction. The feed reconciled all 24 advertised jobs in one response. Two Mumbai records matched employer detail requisition IDs and application links. Their official sources disagree on recency, so the alternate keeps posting dates unknown. Staging execution `job-ai-feed-refresh-staging-v78pf` published both rows under a real native cooldown. |
| Morgan Stanley | Its official Eightfold inventory reconciled 62 Mumbai-area results and published 32 feed-eligible jobs in staging execution `job-ai-feed-refresh-staging-jj2f7` during a native Workday cooldown. |
| Morningstar | The default index query returned zero eligible rows. A comparative Fantastic.jobs run found one incremental Mumbai-area requisition. The official careers landing page returned HTTP 202 in staging. |
| Reliance Retail | The retailer-specific board returned HTML for robots.txt in staging. Group listings alone cannot establish Retail coverage. |
| Marico | Its employer-linked Sense board returned HTML for robots.txt in staging. |
| HDFC Bank | The RippleHire robots URL redirected outside its canonical policy path in staging. |
| Croma | Both official Croma careers URLs returned generic store pages without job records or ATS links in staging execution `job-ai-feed-refresh-staging-db9sr`. The official Tata Jobs directory names Infiniti Retail and sends listing requests to `/bin/tata/jobPostingsFilterServlet`. A form POST to that route returned HTTP 403 from staging in `job-ai-feed-refresh-staging-slswr`. No usable employer-linked inventory was verified. |
| Zepto | Its careers entry returned 202 without inventory data in staging. |
| Fynd | Its careers entry links the hiring.fynd.com board in an iframe. That host returned HTML in place of robots.txt in the staging check. |
| Circana | Its careers entry redirected in staging. |

## Workday index

The existing authenticated Apify fallback returned 29 eligible rows across six employers in the selected Workday cohort. The collector accepted Deutsche Bank 11, Maersk 6, General Mills 5, Mondelēz 4, S&P Global 2, and Visa 1. Morgan Stanley, Morningstar, Diageo India, Kantar, Russell Investments, YouGov and Bayer returned zero eligible rows. These counts are for the original provider comparison and measure eligible index rows. Bayer now selects the Fantastic.jobs actor when its native Workday board is blocked. The targeted query returned seven rows and five passed the configured board, date and Mumbai-area checks. The separate provider cache uses the existing 24-hour lifetime and the actor request has a USD 0.06 charge cap. Full staging execution `job-ai-feed-refresh-staging-jtjxh` published all five as Unverified while the native board was on cooldown. No new connector was enabled in that run. JPMorganChase is an Oracle source and requires a separate official route.

## Remaining scope

The production source report and existing scope audits still apply to the rest of the shortlist. The positive feed states, empty verified inventories, pending connectors, and retired records are distinct. Additional absent employers require an employer-linked job board and validated Mumbai inventory before activation. Prioritize a reusable adapter when the official board exposes a documented total or continuation and working detail links. Record explicit HTTP, access-policy, inventory and date blockers so subsequent passes can skip attempts that have already failed without new evidence. No additional candidate was enabled on a landing-page response alone.

### Backlog from the shortlist

- Already configured in the December 4 full production refresh: NielsenIQ, JioStar, IDFC FIRST Bank, HSBC, Colgate-Palmolive, Amazon, L’Oréal India, PayU, Tata Consumer Products, Asian Paints, Godrej Consumer Products, Hindustan Unilever, Jio Platforms, Mastercard, Procter & Gamble, Nykaa, Pidilite, Barclays, Deloitte, FIS, BCG X, Marsh McLennan, Beiersdorf, Dun & Bradstreet, FedEx, Etraveli Group, Nomura, BlackRock, Abbott, Sanofi, Tata Capital, Johnson & Johnson, TIAA, Equifax, Novartis, and Worldline. This includes partial and empty sources.
- Additional unresolved configured sources: Experian, Nielsen, JPMorganChase, and the Workday employers with zero eligible matches above. The Apify Workday Actor does not cover SmartRecruiters or Oracle.
- Additional pending connectors in the registry: Tata Digital, ICICI Bank, Netflix, Purplle, UBS, and Bloomberg. Reliance Retail, Marico and HDFC Bank are recorded individually above.
- Additional absent targets still to qualify: InCred, HDFC Securities, Axis Mutual Fund, Motilal Oswal, CareEdge, Reliance General Insurance, 360 ONE, RBL Bank, Lupin, Starbucks India, Raymond James, Macquarie, and Jefferies. Validate a Mumbai-area job board and application links before adding.
- The published exclusions for Cargill, Priceline and Atlassian remain in effect. Bain, Epsilon and HighLevel remain role-specific leads.

## Recovery decisions from the published staging feed

The full staging refresh `job-ai-feed-refresh-staging-jtjxh` reported 32 blocked, 4 partial and 21 unconfigured sources. Its published feed contained 42 Unverified Apify rows across 13 of the 24 natively blocked Workday sources. This is a count of published rows, including previously retained rows. The collector accepted 44 index rows before feed publication. The two official alternate routes published 32 Morgan Stanley and two Kantar jobs. Croma was investigated and remains unconfigured.

| Scope | Next action and evidence required |
| --- | --- |
| Workday with published fallback rows | Keep the current fallback. Compare published requisition IDs and validated closures across refreshes. A native recovery requires a permitted official board and a reconciled inventory. |
| 11 Workday employers with no published Apify rows | General Mills and Visa had five and one accepted index rows respectively. The staging cache held seven General Mills and one Visa index record. All matched existing published records by requisition or Workday path. The feed preserves the existing official rows, so a second actor needs to demonstrate incremental listings. Check provider gaps for Morningstar, Diageo India, Pfizer, Apollo Global Management, IQVIA, ISS STOXX, M&G Global Services, RELX / LexisNexis and YouGov only after finding recent official Mumbai requisitions to benchmark. |
| 8 blocked employers outside Workday | Check employer-published sitemaps, alternate ATS boards and documented feeds. Prioritize JPMorganChase, Experian, Nielsen and BookMyShow. If an employer's only inventory is access-restricted, obtain its approved feed or use an independent job index that provides permitted access and employer-linked application URLs. |
| 4 partial sources | Novartis now uses the employer-published descending title order. The old order retrieved 113 of 120 advertised records in the live recheck. The new order reconciled 124 records on three traversals, and a normal seven-day collector run returned complete with seven Mumbai-area jobs and zero within the window. Uber still needs a reconciled traversal. PhonePe requires evidence of continuation beyond its 1,000-row snapshot. Google requires an alternate permitted route for the excluded next page. Keep partial coverage visible until the advertised totals reconcile. |
| 21 unconfigured sources | Group RippleHire, Sense and Darwinbox tenants by platform. Verify one permitted employer-linked inventory before extending an adapter. Each tenant still needs its own Mumbai location, requisition, application-link and pagination validation. Leave employers with no permitted inventory on the watchlist. |

Full staging refresh `job-ai-feed-refresh-staging-vb469` confirmed the Novartis change with 124 listed, seven Mumbai-area jobs and no jobs within the seven-day window. Coverage moved from 64 to 65 successful and four to three partial. Blocked and unconfigured counts remained 32 and 21. The published feed still contained 42 Unverified Apify listings across 13 blocked sources.

Uber staging probe `job-ai-feed-refresh-staging-stbsk` reproduced conflicting totals of 39 and 40 across four pages, with 38 distinct requisitions and one repeat. Repeating the comparison with and without cache revalidation in `job-ai-feed-refresh-staging-wtqdg` produced the same mismatch. Uber remains partial until an inventory reconciles.

Nielsen's corporate careers page linked to SmartRecruiters without exposing individual vacancies. A single Apify Jobo index trial capped at USD 0.025 returned four Nielsen Mumbai results within the seven-day window. All four official SmartRecruiters details loaded with matching posting dates and an application control. This establishes an alternate discovery source. The trial does not establish completeness or feed publication. The older survey programming requisition in the registry returned an expired posting.

The follow-up SmartRecruiters batch queried Nielsen and Experian together. It returned four Nielsen records and no Experian records, at USD 0.01605. The fallback is enabled for Nielsen on full refreshes. It caps a provider request at USD 0.045, reuses the existing 24-hour discovery cache and checks each result against its official board and application page before publication. The native source can remain blocked while these individually confirmed jobs reach the feed. Full staging refresh `job-ai-feed-refresh-staging-7jjcs` published five new Nielsen Mumbai listings after checking their official pages. Experian still needs a permitted inventory.

Measure recoveries using the published staging feed and official requisition IDs. Keep native status and index coverage visible because they measure different things. For a paid provider trial, compare the incremental Mumbai-area requisitions and cost against the current fallback on the same shortlist. For a source that advertises zero vacancies, validate its employer, location scope and terminal response before marking it empty.

## Workday coverage batch

Using the Nielsen staging refresh as the baseline, queried all 24 natively blocked Workday employers through Mobius, Fantastic.jobs and Jobo. The wider Fantastic.jobs and Jobo queries hit their row limits, so the follow-up query narrowed to employers with little or no published index coverage. Revalidated 75 distinct additions against their official Workday job details. Seventy returned open Mumbai-area jobs, one did not confirm an open Mumbai posting, and four detail requests failed. The check stopped further requests to a board after an access denial.

- Enabled employer-specific fallback routes for previously configured Morningstar, Pfizer, ISS STOXX, M&G Global Services, General Mills and YouGov. Fantastic.jobs indexes M&G Global Services under `M&G plc`. Jobo supplied incremental listings for General Mills and YouGov. The production code requires both an indexed Mumbai-area location and a matching Mumbai-area primary location in the official posting URL for these employers. The feed keeps the usual Unverified label for index results.
- Kept the prior fallback for employers with existing index coverage. Visa's candidates overlapped published jobs. IQVIA's broad results contained conflicting primary cities and the tested official detail returned 403. Diageo India, Apollo Global Management and RELX / LexisNexis had no validated incremental Mumbai listings in the batch.
- A separate discovery query covered all 21 unconfigured employers. It surfaced five UBS posting links and one IndiGo SuccessFactors link. A UBS official posting confirmed a Mumbai location and title. Original posting dates and a complete search remain unverified. IndiGo’s linked SAP route excludes `/career` in robots.txt. No unconfigured employer moved to configured in this batch.

The first full staging execution, `job-ai-feed-refresh-staging-v6hbd`, recorded provider timeouts and HTTP errors. Native collection added four General Mills jobs and one Pfizer job, which the following refresh preserved. The corrected execution, `job-ai-feed-refresh-staging-d26c5`, published 25 additional Unverified Workday index rows across five employers compared with the Nielsen baseline. New index rows were M&G Global Services 17, ISS STOXX four, General Mills two, Morningstar one and YouGov one. Each of those 25 requisitions was also checked against its official detail during the batch. Pfizer’s official row retained its original provenance when the index rediscovered it.

Across the two refreshes, the six targeted employers added 30 distinct published jobs. Of the 24 natively blocked Workday employers, 18 now have published index rows, up from 13. Their Unverified inventory increased from 42 to 67 rows. The final registry totals were 107 configured and 21 unconfigured. Apify recorded about USD 1.52 in usage across this validation pass.
