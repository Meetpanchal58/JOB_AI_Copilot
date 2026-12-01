#!/usr/bin/env bash
# One-time setup for the quick feed refresh: a second Cloud Run job built from the same collector image,
# its schedule, the dashboard's Refresh button wiring, and a slower schedule for the full job.
# Safe to run again; it updates what already exists.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  printf 'Usage: bash scripts/setup_quick_refresh.sh PROJECT_ID [REGION]\n' >&2
  exit 2
fi

project="$1"
region="${2:-us-central1}"
full_job="${FEED_FULL_JOB:-job-ai-feed-refresh}"
quick_job="${FEED_QUICK_JOB:-job-ai-feed-refresh-quick}"
service="${DASHBOARD_SERVICE:-job-ai-copilot}"
quick_schedule="${QUICK_SCHEDULE:-50 * * * *}"   # ten minutes before the next hour, clear of a full run at :00
full_schedule="${FULL_SCHEDULE:-0 */3 * * *}"    # the full run is every three hours
timezone="${SCHEDULE_TIMEZONE:-Asia/Kolkata}"
quick_seconds="${QUICK_DEADLINE_SECONDS:-360}"   # stop starting sources after 6 minutes
scheduler="job-copilot-scheduler@${project}.iam.gserviceaccount.com"
runtime="job-copilot-run@${project}.iam.gserviceaccount.com"

image=$(gcloud run jobs describe "$full_job" --project "$project" --region "$region" \
  --format 'value(spec.template.spec.template.spec.containers[0].image)')
account=$(gcloud run jobs describe "$full_job" --project "$project" --region "$region" \
  --format 'value(spec.template.spec.template.spec.serviceAccountName)')
[ -n "$image" ] && [ -n "$account" ] || { printf 'Could not read %s. Create the full job first.\n' "$full_job" >&2; exit 1; }

env_vars="FEED_BUCKET=${project}-job-ai-feed,FEED_MODE=quick,COLLECT_DEADLINE_SECONDS=${quick_seconds},COLLECT_COMPANY_DEADLINE_SECONDS=90,COLLECT_CHALLENGE_BUDGET_SECONDS=60,FEED_WORKERS=6"
if gcloud run jobs describe "$quick_job" --project "$project" --region "$region" >/dev/null 2>&1; then
  verb=update
else
  verb=create
fi
gcloud run jobs "$verb" "$quick_job" --project "$project" --region "$region" \
  --image "$image" --service-account "$account" --tasks 1 --max-retries 0 --task-timeout 720 \
  --set-env-vars "$env_vars"

# The Refresh button's identity starts and watches the quick job; the scheduler identity starts it on schedule.
gcloud run jobs add-iam-policy-binding "$quick_job" --project "$project" --region "$region" \
  --member "serviceAccount:$runtime" --role roles/run.invoker
gcloud run jobs add-iam-policy-binding "$quick_job" --project "$project" --region "$region" \
  --member "serviceAccount:$runtime" --role roles/run.viewer
gcloud run jobs add-iam-policy-binding "$quick_job" --project "$project" --region "$region" \
  --member "serviceAccount:$scheduler" --role roles/run.invoker

uri="https://run.googleapis.com/v2/projects/${project}/locations/${region}/jobs/${quick_job}:run"
if gcloud scheduler jobs describe job-ai-feed-quick --project "$project" --location "$region" >/dev/null 2>&1; then
  sverb=update
else
  sverb=create
fi
gcloud scheduler jobs "$sverb" http job-ai-feed-quick --project "$project" --location "$region" \
  --schedule "$quick_schedule" --time-zone "$timezone" --http-method POST --uri "$uri" \
  --oauth-service-account-email "$scheduler"

# Slow the existing full-run trigger if it has the conventional name; otherwise do it in the console.
if gcloud scheduler jobs describe job-ai-feed-hourly --project "$project" --location "$region" >/dev/null 2>&1; then
  gcloud scheduler jobs update http job-ai-feed-hourly --project "$project" --location "$region" \
    --schedule "$full_schedule" --time-zone "$timezone"
else
  printf 'Set the full job trigger for %s to "%s" in Cloud Scheduler.\n' "$full_job" "$full_schedule"
fi

gcloud run services update "$service" --project "$project" --region "$region" \
  --update-env-vars "FEED_QUICK_JOB=${quick_job}"
printf '\nQuick job: %s (%s). Dashboard now starts it from the Refresh button.\n' "$quick_job" "$quick_schedule"
