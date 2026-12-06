# Collection engine benchmark

## Public Tsenta comparison

Tsenta documents job recommendations with title, location and date filters, full posting details, and detail retrieval from links on several ATS platforms. It documents application support on 30+ employer systems. Its public connector uses an account and OAuth. The public guide provides no collection architecture, per-employer inventory, polling schedule or measured recall. Application support and discovery coverage are separate measures. [Tsenta’s official MCP guide](https://github.com/tsenta/tsenta-mcp)

The benchmark uses employer inventories as ground truth. A job-by-job Tsenta comparison requires a matching export of eligible Tsenta jobs from the same employers and collection window. The published product description does not provide that dataset.

## Implementation

- The public board contract is shared by discovery and collection for Ashby, Greenhouse, Lever and SmartRecruiters. Malformed inventories and duplicates are reported. SmartRecruiters pagination validates the advertised total and no longer applies a country query before the collector can evaluate locations. Existing verified employer-published SmartRecruiters alternatives remain in place.
- Greenhouse's last-modified date is excluded from new posting dates. Ashby retains secondary locations and excludes unlisted jobs. Inline descriptions are used without redundant per-job delays or an older detail-cache substitution.
- Workday checks observed date order before stopping at the date window and reads official details to resolve ambiguous listing locations. Existing rate-group pacing, host cooldowns, bounded retries and persisted caches stay in the request path. The retained-job audit leaves hosts on cooldown out of its allocated detail checks.
- Discovery uses reviewed registry career links without paid search. Verified public ATS proposals can be applied to unconfigured entries. Health-based discovery can register a verified alternative for an existing blocked or failed source while preserving its original configuration. Partial and empty samples require more evidence before activation.
- Apify remains a fallback for allowed cohorts. Each cold request reserves its configured maximum charge against a USD 0.50 aggregate cap per collection. Warm complete results reuse the existing 24-hour cache. Saturated split batches can publish usable rows while remaining marked incomplete.

## Registry and baseline

The registry has 172 entries. There are 128 active employers, including 21 without a connector, plus 21 disabled and 23 retired records. Production at 12:03 IST on December 5, 2026 reported 66 clean collections, seven empty, six partial and 28 blocked. Apify supplied 79 accepted rows across 18 employers before feed deduplication. A warm cache, a partial native read, and an independently verified board can therefore each show different counts.

Six consecutive production publications were two hours apart, with native collection taking 146–246 seconds. The existing scheduler satisfies the cadence for publishing the best available snapshot. Employer cooldowns and the 24-hour external index cache can make individual sources older. Cloud Run staging reused the existing job and bucket.

## Reproducing the comparison

Audit the entire registry against collector status. Add a separate JSON object of confirmed eligible official requisitions, keyed by company name, for recall. Capture official evidence and feed results for the same date window and Mumbai-area criteria. Include each employer with a verified zero as an empty array.

```bash
python -m tools.benchmark_collection --status meta.json --jobs jobs.json --official official-jobs.json
python -m collector.portal_discovery --unconfigured --no-browser
python -m collector.portal_discovery --health status.json --no-browser
```

The recall numerator is an exact company-scoped match on requisition ID, official requisition ID, or a job application URL. The denominator contains only independently captured eligible jobs. Separately track native collection, feed publication and published Unverified rows. A collector status file alone cannot measure recall.

## Seven-day staging refresh

The isolated staging job executed the candidate collector and published a seven-day feed in execution `job-ai-feed-refresh-staging-nlwlp`. Collection took 171 seconds. The retained-job pass checked 18 jobs, recovered six descriptions and confirmed six closures. Before/after rows compare two different times against a changing set of employer sites.

| Measure | Previous staging feed | Candidate staging refresh |
| --- | ---: | ---: |
| Clean collections | 68 | 64 |
| Empty | 7 | 7 |
| Partial | 6 | 3 |
| Blocked | 26 | 30 |
| Failed before listing an opening | 0 | 3 |
| Unconfigured | 21 | 21 |
| Employers with accepted fallback rows | 15 | 16 |
| Accepted fallback rows before feed deduplication | 65 | 79 |
| Published open Unverified jobs | 65 | 65 |
| Independently benchmarked recent Mumbai requisitions matched | 2/2 | 2/2 |

The independent official-API sample covered Spotify, CRED, Meesho, Razorpay, and Dun & Bradstreet. It enumerated 283 global listings and found two Mumbai-area requisitions in the benchmark window. Both appeared in both staging snapshots. This is too small to estimate registry-wide recall. The Nielsen API excluded automated access to the inventory route, so it was excluded from the recall denominator.

The full refresh made one cold Apify call with a USD 0.02 request cap and reused 22 cached company results. Actual provider billing was not reconciled. No new infrastructure was provisioned.

Three native Workday inventories failed with HTTP 303 (S&P Global, Visa and TransUnion CIBIL). The follow-up routes failed Workday inventory reads into the existing permitted fallback and leaves the initial response recorded. No redirects are followed automatically. Other remaining blockers include active employer rate limits, missing or inaccessible robots policies, incomplete PhonePe and Novartis pagination, and 21 pending companies for which discovery found no verified inventory.

The second pending-connector discovery pass checked all 21 active unconfigured companies using reviewed links. Fourteen returned a restriction on a careers or inventory route. Seven remained unresolved. None supplied enough evidence to activate a connector. Examples include RippleHire policy redirects for Axis and HDFC, HTML in place of Marico's Sense policy, and an oversized Netflix page without a validated Eightfold inventory. Results are from staging execution `job-ai-feed-refresh-staging-rldmp`.

The Amazon portal probe verified unfiltered inventory totals of 242 for Mumbai, one for Navi Mumbai, and 21 for Thane. Mumbai offset 25 returned a distinct page. The collector now pages each city, checks counts, and deduplicates across city searches. SuccessFactors sitemap routes also leave title eligibility to downstream review.
