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
