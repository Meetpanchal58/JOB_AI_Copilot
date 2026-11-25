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
on the same host are checked in sequence, and the collector skips the rest of that host for the run if it returns
HTTP 429. The execution logs show the duration of each company check and of the full collection.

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
