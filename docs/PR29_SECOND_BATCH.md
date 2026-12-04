# PR #29 second validation batch

The starting point is the combined first-batch staging publication. It configured 104 sources among 143 candidates, collected 59 natively, and left 30 connectors pending. First-batch contributions were one new connector, zero native recoveries, and 11 fallback listings.

## Pending employer review

The validation task’s effective allowlist omitted the official portal or recruiting hosts identified below. These are exact hostnames. The Cloud restrictions are reported separately from employer policies and listing completeness.

| Employer | Missing Cloud egress | Remaining validation |
| --- | --- | --- |
| Reliance Retail (JioMart, Ajio) | `careers.ril.com`, `rcareers.ril.com` | The group board includes non-Retail roles. The dedicated Retail board has no usable robots policy in the recorded check. A permitted Retail-specific inventory is required. |
| Media.net | `careers.media.net` | The employer page is reachable, but the JavaScript-rendered board has no validated listing feed with stable IDs and original posting dates. |
| UBS | `www.ubs.com` | The official BrassRing search supplies a session-bound first page. Public continuation and original posting dates remain unverified. |
| HDFC Bank | `www.hdfc.bank.in` | Corporate robots returned HTTP 403. The linked RippleHire robots route redirects to authorization. |
| ICICI Bank | `careers.icici.bank.in` | Current and prior careers robots URLs redirect outside their canonical policy paths. The alternative e-sourcing portal requires sign-in. |
| Axis Bank | `axisbank.ripplehire.com`, `www.axis.bank.in` | RippleHire robots redirects to authorization. The reviewed HirePro ARISE route is cohort-specific and does not establish experienced-hire coverage. |
| Marico | `marico.com`, `marico.sensehq.com` | The employer-linked Sense board returns HTML for robots.txt. No permitted listing route has been verified. |
| Bharti Airtel | `airtel.darwinbox.in`, `www.airtel.in` | The employer careers page returned HTTP 301. The supplied Darwinbox board's robots route redirected to login. A permitted destination remains unverified. |
| Flipkart | `www.flipkartcareers.com` | The corporate robots route redirected to the index. The reviewed TurboHire route disallows collection and the HirePro lead is campus-only. |
| Bajaj Allianz (General & Life) | `jobs.bajajgeneral.com` | The verified board covers General Insurance only. Target postings need an authoritative Posted On date, and no official external Life inventory is verified. |
| Google | `www.google.com` | The robots policy excludes the supplied jobs search path. No permitted Google-published equivalent is verified. |
| ICICI Prudential Life | `ismarthire.iciciprulife.com` | The employer-hosted lead covers frontline sales. Earlier recruiting policy checks failed, and no broader dated Mumbai inventory is verified. |
| IndiGo | `www.goindigo.in` | The corporate and careers origins returned HTTP 403 for robots.txt. No permitted alternate inventory is verified. |
| L&T Finance | `www.ltfinance.com` | The corporate careers page is verified, but the parent job-opening route is excluded by policy. The AI Labs board covers a different employer scope. |
| Marks & Spencer | `mandsmyhr.darwinbox.in` | The India help page links directly to [the joint venture’s Darwinbox board](https://mandsmyhr.darwinbox.in/ms/candidatev2/main/careers/home). The proxy denied the tenant’s robots request. The global jobs root returned origin HTTP 403. |
| Tata Digital (Tata Neu) | `www.tatadigital.in` | The verified employer page establishes Mumbai presence. Its dedicated jobs tenant is inactive in the recorded check, and the group listing request returned HTTP 403. |
| Upstox | `service.upstox.com`, `upstox.darwinbox.in` | The employer page supplies public openings with geographic labels. View Details opens the Darwinbox host. The page mapper derives its posted date from creation time and falls back to the current time, so the label is not an original publication date. |
| Urban Company | `careers.urbancompany.com` | Corporate careers robots returned HTML. The previously reviewed HireZ inventory needs employer confirmation for ownership and completeness. |
| Aon | `jobs.aon.com` | The supplied career host's robots.txt returned HTTP 403. No permitted employer-linked jobs endpoint is verified. |
| McKinsey & Company (QuantumBlack) | `gateway.mckinsey.com`, `www.mckinsey.com` | The careers page loads inventory from a gateway whose robots.txt returned HTTP 403. |
| Microsoft | `careers.microsoft.com` | The original careers robots URL redirected outside its canonical policy path. The replacement application host excludes its careers route. |
| National Stock Exchange (NSE) | None for the checked employer pages | The official jobs page and legacy positions page confirm zero vacancies. No application link or populated listing structure could be verified. Retain on the watchlist. |
| Schneider Electric | `careers.se.com` | The supplied career host's robots.txt returned HTTP 403. A permitted listing and detail route is still needed. |
| Sony Pictures Networks India | `www.sonypicturesnetworks.com` | The employer page embeds a Sense board which did not provide a usable robots policy. |
| Purplle | `www.applicanttrackingsystem.co`, `www.purplle.com` | The official careers page loaded, but the linked recruiting host redirected robots.txt outside the canonical path. |
| Bloomberg | `bloomberg.com`, `www.bloomberg.com` | The career page returned an HTTP 403 browser challenge. No permitted Mumbai job inventory was verified. |
| BookMyShow | `in.bookmyshow.com` | The official careers page loaded but did not expose a verifiable complete job inventory in the recorded response. |
| Bayer | `www.bayer.in` | The India career origin returned HTTP 403 for robots.txt. No permitted alternate public Mumbai inventory is verified. |
| Worldline | `api2.successfactors.eu` | The official sitemap listed 201 job URLs. Fifteen plausible India detail pages returned HTTP 200 and none mentioned Mumbai, Navi Mumbai, Thane, or Bombay. Mumbai dynamic search still requires its API to distinguish zero vacancies from incomplete coverage. |
| Netflix | `explore.jobs.netflix.net`, `netflix.eightfold.ai` | The official Mumbai-filtered careers page loaded, but the underlying Eightfold inventory endpoint returned HTTP 403. |

## Novartis native recovery

The prior full staging refresh confirmed 119 distinct Novartis requisitions out of 123 advertised. The isolated staging trace found repeated requisitions across page boundaries with the employer's Date Posted sort. The employer exposes a Job Title sort on the same India inventory. A separate staging traversal of that official sort matched all 123 advertised records with no duplicate requisitions. PR #29 now uses that listing order while keeping the native adapter's count and pagination checks, Mumbai filter, description and date handling, and official detail links.

PhonePe remains partial because its employer snapshot reached the 1,000-row cap and the public board still lacks a verified continuation. Deutsche Bank's native Workday host is still under cooldown. Its 11 cached Unverified listings are first-batch recovery, not incremental second-batch gains. No fallback policy or cache behavior changed in this batch.
