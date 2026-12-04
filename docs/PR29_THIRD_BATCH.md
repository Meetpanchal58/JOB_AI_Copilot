# PR #29 third implementation pass

The starting point is the preceding full staging publication. It had 34 blocked native sources, two partial sources and 30 employers awaiting integration.

## Workday

All 28 native sources were on host cooldown at the start of the pass. Existing paid datasets were checked against each configured employer, Workday board, Mumbai location and publication window. Recovered jobs keep their Unverified status.

| Employer | Native blocker at start | Fallback evidence |
| --- | --- | --- |
| S&P Global | cooldown for spgi.wd5.myworkdayjobs.com | Previous staged warm cache accepted 2 Unverified rows. |
| Morgan Stanley | cooldown for ms.wd5.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Morningstar | cooldown for morningstar.wd5.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| General Mills | cooldown for genmills.wd1.myworkdayjobs.com | Previous staged warm cache accepted 5 Unverified rows. |
| LSEG | cooldown for lseg.wd3.myworkdayjobs.com | Previous staged warm cache accepted 1 Unverified rows. |
| Visa | cooldown for visa.wd5.myworkdayjobs.com | Previous staged warm cache accepted 1 Unverified rows. |
| Deutsche Bank | cooldown for db.wd3.myworkdayjobs.com | Previous staged warm cache accepted 11 Unverified rows. |
| Mondelez | cooldown for mdlz.wd3.myworkdayjobs.com | Verified fallback alias Mondelēz International recovered four rows. |
| Diageo India | cooldown for diageo.wd3.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| DBS Bank | cooldown for dbs.wd3.myworkdayjobs.com | Verified fallback alias DBS recovered one row. |
| Pfizer | cooldown for pfizer.wd1.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| TransUnion CIBIL | cooldown for transunion.wd5.myworkdayjobs.com | Verified fallback alias TransUnion recovered one row. |
| Apollo Global Management | cooldown for athene.wd5.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Ares Management | cooldown for aresmgmt.wd1.myworkdayjobs.com | Previous staged warm cache accepted 2 Unverified rows. |
| Baker Hughes | cooldown for bakerhughes.wd5.myworkdayjobs.com | One returned Workday job was dated November 26, outside the window. |
| IQVIA | cooldown for iqvia.wd1.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| ISS STOXX | cooldown for issgovernance.wd1.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Kantar | cooldown for kantar.wd3.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| M&G Global Services | cooldown for mgpru.wd3.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Maersk | cooldown for maersk.wd3.myworkdayjobs.com | Previous staged warm cache accepted 6 Unverified rows. |
| Marsh McLennan | cooldown for mmc.wd1.myworkdayjobs.com | Four Actor rows were classified as employer sitemap records, outside Workday-index provenance. |
| PwC | cooldown for pwc.wd3.myworkdayjobs.com | Previous staged warm cache accepted 3 Unverified rows. |
| RELX / LexisNexis | cooldown for relx.wd3.myworkdayjobs.com | No correctly attributed match. A different query returned a Renishaw-labelled row on /RiskSolutions/; employer attribution conflicts with the configured board. |
| TIAA | cooldown for tiaa.wd1.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Trafigura | cooldown for trafigura.wd3.myworkdayjobs.com | Previous staged warm cache accepted 2 Unverified rows. |
| Priceline | cooldown for priceline.wd1.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |
| Russell Investments | cooldown for russell.wd5.myworkdayjobs.com | Both returned Workday jobs were dated November 26, outside the window. |
| YouGov | cooldown for yougov.wd103.myworkdayjobs.com | No matching Workday rows in eligible Actor datasets. |

## Other configured sources

| Employer | Adapter | Blocker at start and remediation |
| --- | --- | --- |
| Cargill | radancy | Official robots request returned HTTP 403. |
| BNP Paribas | bnp_paribas | Official robots request returned HTTP 403. |
| JPMorganChase | oracle | Official robots request returned HTTP 403. |
| Tata AIG | sf_rss | Official robots request returned HTTP 406. |
| Nielsen | smartrecruiters | Official robots policy excludes the company postings API. |
| Experian | smartrecruiters | Official robots policy excludes the branded /jobs route. |
| PhonePe | phonepe | Snapshot stops at 1,000 entries with no verified public continuation or total. |
| Bajaj Finance | peoplestrong | The board advertised 12,249 roles but pagination failed at offset 297. The shared adapter now discards an inconsistent traversal on successful restart, with one restart permitted within the original deadline. |

## Pending employers

The enforced task policy allows an official career origin for only Marks & Spencer, Upstox, NSE, and Worldline. Prior tests or current checked official leads supply the evidence below. Cloud absence is distinct from the recorded employer-side policy failure. No further source was enabled.

| ATS | Employer | Missing Cloud egress | Company-specific evidence |
| --- | --- | --- | --- |
| Workday inventory via Paradox | Bayer | `www.bayer.in`, `jobs.bayer.com`, `bayer.wd103.myworkdayjobs.com` | The India careers page links the global Paradox front end, which links the Bayer Workday tenant. Public Workday details exist, but the running Cloud policy does not permit validation of the complete India inventory or Mumbai application flow. |
| SuccessFactors | Worldline | `api2.successfactors.eu` | The official sitemap listed 201 job URLs. Fifteen plausible India detail pages returned HTTP 200 and none mentioned Mumbai, Navi Mumbai, Thane, or Bombay. Mumbai dynamic search still requires its API to distinguish zero vacancies from incomplete coverage. |
| Darwinbox | Bharti Airtel | `airtel.darwinbox.in`, `www.airtel.in` | The employer careers page returned HTTP 301. The supplied Darwinbox board's robots route redirected to login. A permitted destination remains unverified. |
| Darwinbox | Marks & Spencer | `mandsmyhr.darwinbox.in` | The India help page links directly to [the joint venture’s Darwinbox board](https://mandsmyhr.darwinbox.in/ms/candidatev2/main/careers/home). The proxy denied the tenant’s robots request. The global jobs root returned origin HTTP 403. |
| Darwinbox | Upstox | `service.upstox.com`, `upstox.darwinbox.in` | The employer page supplies public openings with geographic labels. View Details opens the Darwinbox host. The page mapper derives its posted date from creation time and falls back to the current time, so the label is not an original publication date. |
| RippleHire | HDFC Bank | `www.hdfc.bank.in`, `hdfcbank.ripplehire.com` | The employer careers page links the RippleHire tenant. Prior corporate robots request returned 403 and the tenant robots path redirected to authorization. |
| RippleHire | Axis Bank | `axisbank.ripplehire.com`, `www.axis.bank.in` | RippleHire robots redirects to authorization. The reviewed HirePro ARISE route is cohort-specific and does not establish experienced-hire coverage. |
| Sense | Marico | `marico.com`, `marico.sensehq.com` | The employer-linked Sense board returns HTML for robots.txt. No permitted listing route has been verified. |
| Sense | Sony Pictures Networks India | `www.sonypicturesnetworks.com` | The employer page embeds a Sense board which did not provide a usable robots policy. |
| BrassRing | UBS | `www.ubs.com`, `jobs.ubs.com` | The supplied India BrassRing search uses jobs.ubs.com. Earlier first-page access was session-bound. Continuation and original dates are unverified. |
| Eightfold | Netflix | `explore.jobs.netflix.net`, `netflix.eightfold.ai` | The official Mumbai-filtered careers page loaded, but the underlying Eightfold inventory endpoint returned HTTP 403. |
| TurboHire and HirePro leads | Flipkart | `www.flipkartcareers.com` | The corporate robots route redirected to the index. The reviewed TurboHire route disallows collection and the HirePro lead is campus-only. |
| SAP E-Recruiting | Reliance Retail (JioMart, Ajio) | `careers.ril.com`, `rcareers.ril.com` | The group board includes non-Retail roles. The dedicated Retail board has no usable robots policy in the recorded check. A permitted Retail-specific inventory is required. |
| iSmartHire | ICICI Prudential Life | `ismarthire.iciciprulife.com` | The employer-hosted lead covers frontline sales. Earlier recruiting policy checks failed, and no broader dated Mumbai inventory is verified. |
| First-party or unconfirmed ATS | Media.net | `careers.media.net` | The employer page is reachable, but the JavaScript-rendered board has no validated listing feed with stable IDs and original posting dates. |
| First-party or unconfirmed ATS | ICICI Bank | `careers.icici.bank.in` | Current and prior careers robots URLs redirect outside their canonical policy paths. The alternative e-sourcing portal requires sign-in. |
| First-party or unconfirmed ATS | Bajaj Allianz (General & Life) | `jobs.bajajgeneral.com` | The verified board covers General Insurance only. Target postings need an authoritative Posted On date, and no official external Life inventory is verified. |
| First-party or unconfirmed ATS | Google | `www.google.com` | The robots policy excludes the supplied jobs search path. No permitted Google-published equivalent is verified. |
| First-party or unconfirmed ATS | IndiGo | `www.goindigo.in` | The corporate and careers origins returned HTTP 403 for robots.txt. No permitted alternate inventory is verified. |
| First-party or unconfirmed ATS | L&T Finance | `www.ltfinance.com` | The corporate careers page is verified, but the parent job-opening route is excluded by policy. The AI Labs board covers a different employer scope. |
| First-party or unconfirmed ATS | Tata Digital (Tata Neu) | `www.tatadigital.in` | The verified employer page establishes Mumbai presence. Its dedicated jobs tenant is inactive in the recorded check, and the group listing request returned HTTP 403. |
| First-party or unconfirmed ATS | Urban Company | `careers.urbancompany.com` | Corporate careers robots returned HTML. The previously reviewed HireZ inventory needs employer confirmation for ownership and completeness. |
| First-party or unconfirmed ATS | Aon | `jobs.aon.com` | The supplied career host's robots.txt returned HTTP 403. No permitted employer-linked jobs endpoint is verified. |
| First-party or unconfirmed ATS | McKinsey & Company (QuantumBlack) | `gateway.mckinsey.com`, `www.mckinsey.com` | The careers page loads inventory from a gateway whose robots.txt returned HTTP 403. |
| First-party or unconfirmed ATS | Microsoft | `careers.microsoft.com` | The original careers robots URL redirected outside its canonical policy path. The replacement application host excludes its careers route. |
| First-party or unconfirmed ATS | National Stock Exchange (NSE) | None for the checked employer pages | The official jobs page and legacy positions page confirm zero vacancies. No application link or populated listing structure could be verified. Retain on the watchlist. |
| First-party or unconfirmed ATS | Schneider Electric | `careers.se.com` | Official Mumbai detail https://careers.se.com/jobs/135012?lang=en-US verifies a real job lead. Prior career robots 403 and denied Cloud egress prevent verifying listing completeness, posting date and native adapter suitability. |
| First-party or unconfirmed ATS | Purplle | `www.applicanttrackingsystem.co`, `www.purplle.com` | The official careers page loaded, but the linked recruiting host redirected robots.txt outside the canonical path. |
| First-party or unconfirmed ATS | Bloomberg | `bloomberg.com`, `www.bloomberg.com` | The career page returned an HTTP 403 browser challenge. No permitted Mumbai job inventory was verified. |
| First-party or unconfirmed ATS | BookMyShow | `in.bookmyshow.com` | The official careers page loaded but did not expose a verifiable complete job inventory in the recorded response. |

## Cloud access

All 89 entries in the second-batch list were missing, including the Marks & Spencer India tenant added after the original 88-host list. The consolidated request includes five additional dependencies for Bajaj Finance, UBS, HDFC Bank and Bayer. Cloud reported that confirmation did not complete. The running task retained configuration `cecfgver_6b119f57a6e081a1af88ec717d20f838`. The [94 exact hostnames](PR29_VALIDATION_HOSTS.txt) are listed one per line.
