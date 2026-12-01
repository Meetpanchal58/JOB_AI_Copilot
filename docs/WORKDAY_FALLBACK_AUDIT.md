# Workday fallback audit — December 1, 2026

The cohort is the 21 companies fully blocked by Workday 429s in Cloud Run execution
`job-ai-feed-refresh-ptjvf`. The audit used headless Playwright to inspect official career
pages, rendered links, embedded JSON and job widgets. Direct extraction used the collector's
robots policy and request pacing. The production Workday application destinations were
checked against employer-published URLs and requisition IDs without opening the blocked
routes or submitting applications.

## Verified live fallbacks

| Company | Official portal and method | Live listings in the queried scope | Mumbai metro | Retained in seven-day collector run |
| --- | --- | ---: | ---: | ---: |
| Morgan Stanley | [Morgan Stanley on Eightfold](https://morganstanley.eightfold.ai/careers/search). Mumbai search JSON with six pages reconciled against the reported total. The detail API provides the description and the matching Workday application destination. Sample `JR047158`. | 59 (Mumbai search) | 59 | 34 |
| Marsh McLennan | [Marsh careers](https://careers.marsh.com/global/en/search-results/). Phenom's India search widget and public detail pages. The detail data supplies the matching application destination. Sample `R_370433`. | 92 (India) | 33 | 14 |
| TIAA | [TIAA India jobs](https://careers.tiaa.org/jobs?filter%5Bcountry%5D%5B0%5D=India). Nine pages of server-rendered Paradox inventory and JobPosting JSON-LD details. The detail requisition matches the published application destination. Sample `R260600051`. | 83 (India) | 38 | 13 |
| Diageo India | [Diageo Search and Apply](https://www.diageo.com/en/careers/search-and-apply). The site's [ConnectID jobs API](https://diageo-prod-api.connectid.cloud/api/jobs?country=India&page=1&limit=10) supplied titles, locations, dates, descriptions and Workday destinations across five pages. Includes India secondary locations. Sample `JR1132551`. | 44 (India facet) | 0 | 0 |

The fallback dispatcher was exercised with a simulated restriction on the primary source
and live responses from the alternatives. The counts are snapshots. Diageo's zero is the
observed result for the Mumbai filter, and the flag verifies only the alternate inventory.
All four integrations still need Cloud Run validation. The job inventory API returned HTTP
401 from this workspace, which had no configured Google Cloud identity.

## Other companies reviewed

An em dash means there was no verified count for that scope.

| Company | Official route and evidence | Listings / Mumbai | Remaining blocker |
| --- | --- | ---: | --- |
| S&P Global | [Corporate careers](https://www.spglobal.com/en/explore-s-p-global/careers) links to the [SPGI job board](https://careers.spglobal.com/jobs). | — / — | The board's robots request returned 403. |
| Morningstar | [Corporate careers](https://www.morningstar.com/company/careers) returned 202 and exposed no rendered listings or structured job inventory. | — / — | No independently verified inventory. |
| LSEG | [Corporate careers](https://www.lseg.com/en/careers) links to the original Workday board and a Beamery talent community. | — / — | No separate inventory verified. |
| Mondelēz | [India search](https://www.mondelezinternational.com/careers/jobs/?countrycode=IN) exposed Workday alerts and a [recruiting talent community](https://recruiting.mdlz.com/global/en/jointalentcommunity). The recruiting platform's search-results route returned 404. | — / — | No separate pageable inventory with details verified. |
| DBS Bank | [DBS careers](https://www.dbs.com/careers/default.page). Rendered page and embedded state link to the DBS Workday inventory. | — / — | No separate list/detail route verified. |
| Baker Hughes | [Phenom job search](https://careers.bakerhughes.com/global/en/search-results) reconciled the India listing count. A sampled Mumbai detail had a date and description, and two sampled detail pages lacked job data. | 42 / 17 | Detail and application destination coverage remains unverified. |
| IQVIA | [Employer careers board](https://jobs.iqvia.com/en/jobs). | — / — | The board's robots request returned 403. |
| ISS STOXX | [Corporate careers](https://www.iss-stoxx.com/about/careers/). | — / — | The careers page returned 403 under its robots policy. |
| PwC | [India job search](https://www.pwc.in/careers/job-search.html) and the independent [Acceleration Centres board](https://jobs-ta.pwc.com/global/en/search-results). Phenom pagination returned a scoped inventory and sample dated descriptions on the latter. | 902 / 5 (Acceleration Centres) | This inventory covers the Acceleration Centres. Coverage of the blocked experienced-hire board was not established. |
| Trafigura | [Corporate careers](https://www.trafigura.com/careers/) links global openings to the original Workday tenant. | — / — | No separate inventory verified. |
| General Mills | [India careers](https://www.careers.generalmills.co.in/). Rendered search links go to the original Workday tenant. | — / — | No separate India inventory verified. |
| Deutsche Bank | [Mumbai search](https://careers.db.com/professionals/search-roles/#/professional/results/?country=81&city=162), linked from the official Mumbai page. The inspected search shell and scripts exposed no extractable Mumbai inventory. | — / — | No separate list/detail route verified. |
| TransUnion CIBIL | [Careers at TU](https://www.transunioncibil.com/careers/careers-at-tu) and [TransUnion Corporate Careers](https://www.transunion.com/about-us/careers/corporate-careers). Both send openings to the original Workday tenant. | — / — | No separate India inventory verified. |
| Kantar | [Employer job search](https://careers.kantar.com/job-search). Its published job widget API returned a single India requisition for Gurgaon with a description and an official apply URL. | 1 / 0 (widget India filter) | Coverage of the blocked Workday Mumbai inventory was not established. |
| M&G Global Services | [M&G careers](https://group.mandg.com/careers), the corporate redirect destination, sends openings to the original Workday tenant. | — / — | No separate inventory verified. |
| Maersk | [Vacancies](https://www.maersk.com/careers/vacancies) exposes a careers API in its rendered application. The vacancies API returned 401 without credentials. | — / — | The API requires authorized access. |
| RELX / LexisNexis | [RELX careers](https://www.relx.com/careers/join-us) could not load its robots policy. [LexisNexis careers](https://www.lexisnexis.com/global/careers.page) loaded and exposed Workday links. | — / — | No separate India inventory verified. |
