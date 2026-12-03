# Deploy the job dashboard to GCP Cloud Run

The hosted dashboard displays the job feed and links to employers. Resume tailoring can be switched on there too:
see [HOSTED_FEATURES.md](HOSTED_FEATURES.md). Run the local app for Auto Apply and the application tracker. The
dashboard image contains no private data and no browser; your resume and LLM key reach it only through Secret
Manager when you enable tailoring.

## 1. Set up the service

In a billing-enabled project, open [Google Cloud Shell](https://shell.cloud.google.com/). From your checkout
of this repository, run the following as a user with permission to enable APIs, provision resources, manage
their IAM policies and deploy Cloud Run services. If Cloud Shell needs to clone the private repo, sign in with
the GitHub account that can read it.

```bash
export PROJECT_ID=your-gcp-project-id
export REGION=us-central1
bash scripts/setup_cloud_run.sh "$PROJECT_ID" "$REGION"
```

The script creates a `job-ai-copilot` service, an Artifact Registry repository, separate build and runtime
service accounts, a private feed bucket and a private Cloud Build staging bucket. It builds the first image
and mounts the feed bucket read-only. The service requires authentication.

## 2. Give yourself browser access

In the GCP Console, open **Cloud Run → job-ai-copilot → Security**. Select **Require authentication → Identity-Aware Proxy (IAP)** and save.
Give your Google account **IAP-secured Web App User** access to this service. For a personal project outside a
Google Cloud organization, follow the console's one-time custom OAuth client setup for IAP. Open the URL
printed by the setup script and sign in. [Cloud Run IAP setup](https://docs.cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run)

## 3. Upload and refresh the feed

From a checkout with your generated `web/data/jobs.json` and `web/data/meta.json`, run the upload command below.
If you need to create or refresh the files first, run the collector and feed builder. Use a GCP identity with
permission to upload and replace objects in the feed bucket.

```bash
python3 collector/collector.py --days 7 > /tmp/job-ai-roles.jsonl
python3 tools/build_feed_json.py /tmp/job-ai-roles.jsonl
gcloud storage cp web/data/jobs.json web/data/meta.json "gs://${PROJECT_ID}-job-ai-feed/" --project "$PROJECT_ID"
```

Upload these two feed files only. The dashboard loads them from the mounted bucket, so feed refreshes
do not require a new build. Cloud Storage mount caching can delay a refresh briefly.

### Use hosted listings in the local assistant

Download `jobs.json` from the feed bucket in the Cloud Storage console, or use `gcloud storage cp` on the
computer running the assistant. Set `JOBS_FILE` to the downloaded file's absolute path and start the local
app as shown in the [README](../README.md#quick-start). With the assistant running at `localhost:8000`, click
**Open in local app** on a dashboard listing to select it for tailoring or Auto Apply. Download a newer
copy of `jobs.json` if a recently discovered role is missing locally. You can download `meta.json` alongside
it to show the refresh time in the local app.

### Schedule feed refreshes

From your checkout in Cloud Shell, build the collector image and create its service accounts.

```bash
bash scripts/prepare_feed_job.sh "$PROJECT_ID" "$REGION"
```

In **Cloud Run → Jobs → Deploy container**, paste the collector image URL printed by the script. Name the job
`job-ai-feed-refresh`, select the same region as the dashboard, and set the number of tasks to 1. Under
**Containers, Networking, Security**, set `FEED_BUCKET` to `${PROJECT_ID}-job-ai-feed` (the bucket name only),
select the printed `job-copilot-collector` service account, and set the task timeout to 2700 seconds and retries
to 0. Leave the container command and arguments blank to use the image defaults. The collector checks the past
seven days by default. You can set `FEED_DAYS` to a larger number for an initial backfill.
The job checks up to four career hosts at a time by default. Set `FEED_WORKERS` to adjust concurrency. Companies
on the same host are checked in sequence. All Workday tenants (`*.myworkdayjobs.com`) sit behind one Cloudflare
zone, so their requests are paced as a single group (one request every 3 seconds) regardless of `FEED_WORKERS`.
Each Workday tenant is read with as few requests as possible: India only (the tenant's country or city facet),
newest first, stopping at the first page that reaches past the collection window; usually one or two requests.
If a challenge blocks only a posting's detail page, the role is still kept from the official listing (title,
location, apply link and the listing's "Posted N days ago" date) with `detailPending: true` and no description;
a later run fills the description in. Each run starts with the sources that were blocked or skipped in the
previous run (from `meta.json` → `sources`), so the same companies are not always the ones left out.
Transient errors (5xx, timeouts) are retried with backoff. Plain HTTP 429 responses can be retried
within the per-group wait budget (`COLLECT_CHALLENGE_BUDGET_SECONDS`, default 300). For HTTP 429 and 503,
`Retry-After` accepts seconds and HTTP dates. Waits longer than two minutes, or beyond the
remaining company budget, are kept in `rate-state.json` for later executions.
A challenge or access refusal pauses requests to the responding host for three hours. Plain rate
limits also increase the request spacing for the affected rate group for three hours. The collector stops starting new companies
after `COLLECT_DEADLINE_SECONDS` (default 2100) so the run finishes within the 2700-second task timeout; any
company not started is reported as skipped. With multiple workers, the collector uses the previous run's
per-source durations to start longer groups ahead of shorter groups within the same retry priority.
The shared Workday pacing and the number of workers stay the same. The execution logs show the duration of each
company check, a coverage summary, and separate timings for collection, preparation, semantic review,
and publication. Compare these timings and coverage in staging before increasing the scheduler frequency.

PeopleStrong counts time spent in network requests toward its pacing intervals. For each tenant the
collector spaces request starts by at least 0.5 seconds and listing-page starts by at least one second.
It honors any longer robots crawl delay. When a tenant's listing is in newest-first posting-date order (checked on
every row read), paging stops once it passes the collection window; Bajaj Finance has about 12,500 rows (127 pages),
so this skips most of its pages. A listing that is not in date order is still read in full.

**Zwayam (Axis Max Life).** The search is sorted by `modifiedDate`, newest first. When every row carries that date
and the order holds, paging stops once rows were last changed before the collection window (a posting cannot be
published after its last change), and older rows skip their detail request. Each page logs its row count and time.
If the rows carry no usable date, a source with `full_read_hours` (Axis: 24) reads its whole list at most once per
that many hours; runs in between keep its last published record (`deferred: true` in `meta.json` → `sources`).

**Mumbai scope.** Employers whose India data hiring is recorded outside Mumbai, Navi Mumbai and Thane, and which
showed no Mumbai listing in the 29 Nov 2026 refresh, are marked `"outside_mumbai": true, "enabled": false` in
`collector/ats_config.json`. They are not fetched, appear as `disabled` in Collection Health with the reason, and can be
re-enabled by setting `enabled` to `true`.

**Stored descriptions.** Before collecting, the refresh job hands the collector the descriptions already in
`jobs.json` that were read from the official detail page within the last day (`FEED_DETAIL_REUSE_HOURS`, default
24; each role records `detailCheckedAt`). A role that is still on its official listing reuses that description
instead of downloading its detail page again, so large boards (Nomura, HSBC, Bajaj Finance) mostly fetch details
only for new roles. `sources` → `detail_cached` counts reused details. The separate `detail-cache.json` object also stores successfully fetched details for postings
subsequently filtered out by date or location. Reuse requires a matching source, requisition and link.
The object keeps up to 16 MiB of recent records. Listed details are reread after 24 hours by default.

**Overlapping runs.** Full, quick, and manual jobs that share a feed bucket also share the
generation-checked `refresh-lease.json` lease. A job that finds an active lease exits before
contacting any career sites. The holder releases it after collection and publication, including on
handled failures. A terminated execution can leave the lease active for up to two hours.
Keep every participating job's task timeout below two hours. Generation checks still protect
feed publication during rollout. Paid JD reviews stop starting after `JD_REVIEW_SECONDS` (default 300).

Each source in `meta.json` → `sources` has a `state`, and `meta.json` → `coverage` counts them:
`ok` (listings returned, no errors; the only state counted as `successful`), `empty` (answered with zero listings;
usually a wrong board or site), `partial` (some listings read before an error or block), `blocked`, `failed`,
`skipped`, `unconfigured` (no integration) and `disabled` (screened candidate not yet enabled). `configured`
counts enabled sources with an adapter; `failed` is `configured − successful`.

Click **Create**, then **Execute**. After the execution succeeds, reload the dashboard and check **Last refreshed**.
The collector merges the new results with the current feed in the bucket.

```bash
gcloud run jobs add-iam-policy-binding job-ai-feed-refresh --project "$PROJECT_ID" --region "$REGION" \
  --member "serviceAccount:job-copilot-scheduler@$PROJECT_ID.iam.gserviceaccount.com" --role roles/run.invoker
```

On the Cloud Run job's **Triggers** tab, choose **Add Scheduler Trigger**. Name it `job-ai-feed-hourly` and use
`0 * * * *` for hourly or `0 */2 * * *` for every two hours. Select your time zone and the printed
`job-copilot-scheduler` service account, then create the trigger. Confirm an execution appears in the job's
history after the first scheduled time. [Schedule Cloud Run jobs](https://cloud.google.com/run/docs/execute/jobs-on-schedule)

For later collector updates, rerun `scripts/prepare_feed_job.sh` to build the new image. Update the existing job
with the image URL printed by the script. The schedule targets the same job name.

```bash
gcloud run jobs update job-ai-feed-refresh --project "$PROJECT_ID" --region "$REGION" \
  --image "$REGION-docker.pkg.dev/$PROJECT_ID/job-ai-copilot/feed-collector:latest"
```

### Quick and full refresh

The collector has two modes, set by `FEED_MODE` (or `--mode` on `collector.py`):

- **full** (default): checks every source. It takes up to 45 minutes because all Workday tenants share one paced
  lane. Run it every three hours.
- **quick**: re-checks only sources whose last state was not `ok`, sources not collected for 6 hours
  (`COLLECT_QUICK_STALE_HOURS`), and new sources. Workday tenants that were blocked in each of the last two runs
  (`COLLECT_QUICK_BLOCKED_STREAK`) are left for the full run, because retrying them straight away only spends
  the shared challenge budget. Sources it skips keep their last status in `meta.json`. Quick runs use short
  limits (about six minutes) and finish in a few minutes.

Each source in `meta.json` also records `checked_at` and `blocked_streak`, and `meta.json` has `refresh_mode`.

Run this once to create the second job, its schedule and the Refresh button wiring. It reuses the full job's
image and service account:

```bash
bash scripts/setup_quick_refresh.sh "$PROJECT_ID" "$REGION"
```

It creates `job-ai-feed-refresh-quick` (`FEED_MODE=quick`), schedules it at minute 50 of every hour
(`job-ai-feed-quick`), moves the existing `job-ai-feed-hourly` trigger to every three hours, grants the dashboard
permission to start and watch it, and sets `FEED_QUICK_JOB` on the dashboard. The Refresh button then starts the
quick job. It is disabled while either job is running, so two runs never publish at once. Later releases update
the quick job's image in `cloudbuild.yaml`, and a deploy starts a quick run instead of a full one. If
`FEED_QUICK_JOB` is not set, or the job does not exist, the button starts the full job as before.

### LinkedIn source (every three hours)

`collector/linkedin_jobspy.py` adds LinkedIn roles through python-jobspy's public guest endpoint. It never logs
in and never uses a LinkedIn cookie or session. linkedin.com's robots.txt does not cover these paths, so this
source does not go through `RobotsPolicy`; Meet approved it as a one-off exception on 3 Dec 2026, recorded in
`collector/linkedin_jobspy.json` (`robots_exception`). Set `"enabled": false` there to switch it off.

What one run does:

- searches `Mumbai, India`, last 7 days, for each search term (5) across Meet's LinkedIn company IDs in batches of
  20, reading only the first 3 pages per search, 3 to 5 seconds between requests
- drops titles on the NOT-list (`title_exclude`), IT services firms (`exclude_companies`), roles outside the
  Mumbai metro unless they are remote in India, and roles that duplicate a job the feed already has from a
  company's own career site (same company and title)
- reads at most 40 job pages per run for the description; descriptions already in the feed are reused. Roles
  whose description asks for more than 4 years at the minimum, or whose level is Director or above, are dropped
- on HTTP 429 it waits 60 s, then 180 s, then stops. The run still exits 0 and the source is recorded in
  `meta.json` as `partial` (or `blocked` when nothing was read). Feed rows carry `"source": "LinkedIn"`

Set it up once (after the full job exists):

```bash
bash scripts/setup_linkedin_refresh.sh "$PROJECT_ID" "$REGION"
gcloud run jobs execute job-ai-feed-linkedin --project "$PROJECT_ID" --region "$REGION"
```

It creates the Cloud Run job `job-ai-feed-linkedin` (command `python -m tools.refresh_linkedin_feed`, same image
and service account as the full job) and the Cloud Scheduler trigger `job-ai-feed-linkedin` at
`35 1-22/3 * * *` Asia/Kolkata. It shares the feed's refresh lease and waits up to 12 minutes for a running full
or quick refresh to finish. Releases update its image through `cloudbuild.yaml` once it exists. To try it by hand,
`bash scripts/run_linkedin_source.sh --dry-run` prints the roles without publishing.

`LINKEDIN_JOBSPY_PROXY` (optional, unset by default) routes LinkedIn requests through a proxy. Cloud Run's
outbound addresses are shared Google addresses, so LinkedIn may answer with 429 more often than from a home
connection; check `meta.json` → `sources.LinkedIn` after the first few runs.

## 4. Roll out code updates

### Automatic releases from GitHub

Run this once from your repository checkout in Cloud Shell, after both the dashboard service and the
`job-ai-feed-refresh` job exist. Sign in to `gh` with a GitHub account that can manage repository variables.
The script creates the Google Cloud identity for this repository's release workflow and sets its GitHub
configuration variables. GitHub exchanges an OIDC token for temporary access on each release.

```bash
bash scripts/setup_release.sh "$PROJECT_ID" "$REGION"
```

If you previously enabled a separate Cloud Build push trigger for `main`, disable that trigger to avoid two
deployment pipelines. Leave the Cloud Scheduler trigger for `job-ai-feed-refresh` enabled.

Open GitHub **Actions → Release to Cloud Run → Run workflow**, select `main`, and run it once for the latest
commit. Thereafter a push to `main` tests the repo, builds and publishes both images through Cloud Build, updates
the existing dashboard and collector in the same GCP project, and starts a feed refresh. A newer commit can
supersede an older queued deployment. Once a deployment starts, the next deployment waits for it.

After a release, check the dashboard's latest revision in Cloud Run and the collector execution in
**Cloud Run → Jobs → job-ai-feed-refresh → Executions**. The GitHub run waits for the deployment and the launch
of the refresh. The collector publishes the feed after its execution completes, and the dashboard reads it when
opened or reloaded. Scheduled refreshes continue between releases. The local assistant follows the code in your
local checkout.

### Manual release

For a manual release from the repo, run:

```bash
gcloud builds submit . --project "$PROJECT_ID" --region "$REGION" \
  --config cloudbuild.yaml \
  --service-account "projects/$PROJECT_ID/serviceAccounts/job-copilot-build@$PROJECT_ID.iam.gserviceaccount.com" \
  --gcs-source-staging-dir "gs://${PROJECT_ID}-job-ai-build/source" \
  --substitutions "_REGION=$REGION"
```

The manual command updates the dashboard image on the existing service. IAP and the feed mount are part of
the service configuration.

## Checks after deployment

- Open the URL and confirm it prompts you to sign in, then displays the feed. Open `/healthz` at the same URL
  to verify the service is responding.
- If the page opens but has no jobs, check that both JSON files are present at the root of the feed bucket.
- If opening the URL returns 403, verify IAP is enabled and the signed-in Google account has access.
- Keep minimum instances at the default of zero initially. If cold starts are noticeable, you can
  set one minimum instance in Cloud Run. That incurs idle cost.

If the first `gcloud builds submit` says the caller lacks permission to use the project, rerun the
setup script from the latest checkout. It creates the Google-managed Cloud Build service agent and
grants that identity `roles/cloudbuild.serviceAgent`. IAM changes may take a few minutes to take
effect. If the service agent already has the role and the error persists, have the project admin
verify that your Cloud Shell account has `serviceusage.services.use`.
[Cloud Build troubleshooting](https://docs.cloud.google.com/build/docs/troubleshooting#build_submit_failure_due_to_missing_service_agent_permissions)

If a build reports only that a step failed, open that build in **Cloud Build → History** and expand
the failed step. This pipeline sends the step output to Cloud Logging.
[View Cloud Build logs](https://docs.cloud.google.com/build/docs/securing-builds/store-manage-build-logs#view-cloud-build)

The hosted feed needs no LLM key. For hosted resume tailoring, store the key in Secret Manager with
`scripts/enable_hosted_tailoring.sh` ([HOSTED_FEATURES.md](HOSTED_FEATURES.md)). Keep keys for the local app in
your keyring or gitignored `.env`.

## Automatic JD review (optional)

The refresh job can classify each new job description with an OpenAI model, keep only verbatim evidence, and cache
the result in `gs://${PROJECT_ID}-job-ai-feed/jd-analysis-cache.json` so a description is never paid for twice. It
stays off until the job has `OPENAI_API_KEY`, `JD_LLM_MODEL` and positive token prices. When it is off,
`meta.json` → `semantic_review.note` says which setting is missing, and the dashboard's **Collection health**
shows the same note.

```bash
bash scripts/enable_automatic_jd_review.sh "$PROJECT_ID" "$REGION" MODEL INPUT_USD_PER_MILLION OUTPUT_USD_PER_MILLION
```

Use the model's current published prices. Each call reserves a conservative maximum against
`JD_MONTHLY_BUDGET_USD` (default 5) before the request is sent, and the reservation is reconciled to the reported
token usage afterwards; a failed API call releases its reservation. To verify, execute the job once and check:

```bash
gcloud storage cat "gs://${PROJECT_ID}-job-ai-feed/meta.json" \
  | python3 -c "import json,sys; print(json.dumps(json.load(sys.stdin)['semantic_review'], indent=2))"
```

`enabled: true` with `reviewed` or `cached` above zero confirms it ran. `invalid` counts outputs rejected because the
evidence was not verbatim in the description, `budget_skipped` counts descriptions deferred by the monthly budget,
and `stopped` names an API error that ended the run's reviews early.

## Staging and rollback for collector changes

Build the collector image with `docker build -f collector/Dockerfile -t collector-pr-test .`. The pull request workflow checks that its refresh entry point imports in a container with networking disabled. Browser discovery runs separately from the deployed collector.

Create a separate staging job and dashboard in `us-central1`. Give the staging collector service account read and write access to objects in an isolated feed bucket. Give the staging dashboard read access to that bucket. To deploy and execute the staging job, the operator needs Artifact Registry image access, Cloud Run job creation and execution permissions, and Service Account User on the staging runtime account. A scheduler identity needs Run Invoker on the staging job. For semantic review, configure `JD_LLM_MODEL`, the budget and model rates on the staging job, and grant the staging runtime account Secret Accessor on its authorized `OPENAI_API_KEY` secret.

Run at least two scheduled refreshes against the staging bucket. Check the execution time, memory, per-source state, eligible job counts, list and detail rendering, and the semantic review status. Exercise a failed source and verify its existing jobs remain available. Confirm time budgets with `COLLECT_DEADLINE_SECONDS` and `COLLECT_COMPANY_DEADLINE_SECONDS` (defaults 2100 and 180 seconds). Check scheduler and job logs before promoting an image.

Before deployment, record the current job image digest and save copies of the matching `jobs.json` and `meta.json` generations. For rollback, pause the affected scheduler and wait for any running execution to finish or cancel it. Update the job to the previous image digest. If feed recovery is needed, restore both saved files using generation preconditions. Verify the dashboard and run the restored job once before resuming the scheduler. Production promotion and rollback require the operator's approval.
