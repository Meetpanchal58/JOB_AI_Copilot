# Workday fallback staging validation

Cloud Run Jobs inventory returned HTTP 401 on December 1, 2026. Codex Cloud had no
configured Google Cloud identity.

## Authenticate

Open Google Cloud Shell and confirm the account with
`gcloud auth list --filter=status:ACTIVE --format='value(account)'`. If empty, run
`gcloud auth login` and complete sign-in. Keep credentials in the terminal or the
identity provider. Alternatively, connect the same authorized Google Cloud identity
to the Codex Cloud environment before resuming validation.

Use an account with Cloud Build Editor, Cloud Run Developer, Cloud Scheduler Admin,
and Logs Viewer in staging, Service Account User on its build, runtime and Scheduler identities,
and Storage Object Viewer on the staging bucket. The build account needs Artifact Registry
Writer, Logs Writer and read access to the private build source bucket. The runtime
account needs Storage Object User on the staging feed bucket. The Scheduler account
needs Cloud Run Invoker on the staging job. The operator also needs permission to
inspect the staging bucket and repository and to upload the build source archive.

## Build and execute on isolated staging

Use existing isolated staging resources. If they are missing, create them using the
[Cloud Run guide](CLOUD_RUN.md#staging-and-rollback-for-collector-changes). In the repository
checkout in Cloud Shell:

```bash
git fetch origin workday-official-fallbacks
git switch --detach origin/workday-official-fallbacks

STAGING_PROJECT=your-gcp-project
STAGING_REGION=us-central1
STAGING_JOB=job-ai-feed-refresh-staging
STAGING_BUCKET=your-existing-private-staging-bucket
STAGING_REPO=your-existing-artifact-repository
STAGING_BUILD_BUCKET=your-existing-private-build-bucket
STAGING_BUILD_SA=your-staging-builder@"$STAGING_PROJECT".iam.gserviceaccount.com
STAGING_SCHEDULER=job-ai-feed-refresh-staging
STAGING_SCHEDULER_SA=your-staging-scheduler@"$STAGING_PROJECT".iam.gserviceaccount.com

gcloud run jobs describe "$STAGING_JOB" --project "$STAGING_PROJECT" --region "$STAGING_REGION"
gcloud storage buckets describe "gs://$STAGING_BUCKET"
```

Confirm both resources are staging before continuing. Match the staging job's network
and egress settings to the production settings being evaluated.

```bash
STAGING_TAG=$(git rev-parse --short HEAD)
STAGING_IMAGE="$STAGING_REGION-docker.pkg.dev/$STAGING_PROJECT/$STAGING_REPO/feed-collector-staging:$STAGING_TAG"
gcloud builds submit . --project "$STAGING_PROJECT" --region "$STAGING_REGION" \
  --config collector/cloudbuild.staging.yaml \
  --service-account "projects/$STAGING_PROJECT/serviceAccounts/$STAGING_BUILD_SA" \
  --gcs-source-staging-dir "gs://$STAGING_BUILD_BUCKET/source" \
  --substitutions "_IMAGE=$STAGING_IMAGE"

gcloud run jobs update "$STAGING_JOB" --project "$STAGING_PROJECT" --region "$STAGING_REGION" \
  --image "$STAGING_IMAGE" --tasks 1 --max-retries 0 --task-timeout 2700s \
  --update-env-vars "FEED_BUCKET=$STAGING_BUCKET,FEED_MODE=full,FEED_DAYS=7,FEED_WORKERS=4,FEED_AUDIT=1,JD_MONTHLY_BUDGET_USD=0"
gcloud run jobs execute "$STAGING_JOB" --project "$STAGING_PROJECT" --region "$STAGING_REGION" --wait
```

This run enables execution audit evidence and sets the paid model-review budget to zero.
A run with no actual Workday restriction does not establish fallback behavior. Use natural
restrictions on ordinary job egress for that check.

Set up the staging trigger. Use `create` for a new trigger and `update` for an existing one.

```bash
SCHEDULER_ACTION=create
gcloud scheduler jobs "$SCHEDULER_ACTION" http "$STAGING_SCHEDULER" \
  --project "$STAGING_PROJECT" --location "$STAGING_REGION" \
  --schedule '0 */3 * * *' --time-zone Asia/Kolkata --http-method POST \
  --uri "https://run.googleapis.com/v2/projects/$STAGING_PROJECT/locations/$STAGING_REGION/jobs/$STAGING_JOB:run" \
  --oauth-service-account-email "$STAGING_SCHEDULER_SA"
```

## Export evidence

Use Scheduler history and Cloud Run timestamps to verify two consecutive scheduled starts
three hours apart. Exclude the manual test from that cadence check. For each execution:

```bash
gcloud run jobs executions list --job "$STAGING_JOB" --project "$STAGING_PROJECT" --region "$STAGING_REGION"
STAGING_EXECUTION=replace-with-execution-name
gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=\"$STAGING_JOB\" AND labels.\"run.googleapis.com/execution_name\"=\"$STAGING_EXECUTION\"" \
  --project "$STAGING_PROJECT" --order asc --limit 2000 --format json > "$STAGING_EXECUTION.logs.json"
gcloud storage cp "gs://$STAGING_BUCKET/audit/$STAGING_EXECUTION.json" .
```

Share the two execution names, logs, and audit JSON files. In each audit, check
`primary_error` for genuine restrictions and `active_source` for the actual fallback.
The audit records fresh requisitions before merging with saved feed jobs. For each
company, independently reconcile the official inventory for the same snapshot, Mumbai
metro filter, and seven-day window. Recall is the percentage of unique eligible
reference requisitions that appear in the audit with a description and a verified
application URL. Match canonical requisition IDs. A verified zero has no denominator.
An unavailable or incomplete reference leaves recall unmeasured. Measure company
coverage separately across all 21 companies. The 95% target requires an independent
reference, even when the alternative reconciles its own advertised count.

## Local Workday refresh

From a Linux checkout, run `bash scripts/refresh_workday_local.sh` to check the
16 candidates from the staging audit. Pass company names to narrow the run:

```bash
bash scripts/refresh_workday_local.sh 'General Mills' 'Morningstar'
```

The script requires Python 3 and `flock`. It can run as a cron or systemd user
task on a machine that is normally online. Use the absolute checkout path in
the scheduled command. The script reuses robots, cooldown and detail state from
`private/workday-local/` and locks that directory during refreshes. It writes the
latest candidate records to `jobs.jsonl` and the per-source audit to `status.json`.
These are collector outputs before recommendation ranking. They are local files
and the script does not upload or publish them to the feed. A blocked or partial
source remains visible in the audit even if its local results file is empty.

To validate an employer-alert discovery source, first obtain a real alert from
the employer's public subscription. Check the sender and whether the message
contains a new matching vacancy, a canonical employer URL or requisition ID,
and a usable posting date. Include those checks in a staging audit before
claiming coverage. Alerts cover the jobs the employer sends after subscription,
so their delivery cannot establish completeness for the existing inventory.
