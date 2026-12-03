#!/usr/bin/env bash
# One-time setup for the LinkedIn source: a Cloud Run job built from the collector image that runs only
# tools/refresh_linkedin_feed.py, and a Cloud Scheduler trigger every three hours. Safe to run again.
#
# LinkedIn is read through python-jobspy's public guest endpoint only: no login, no cookie, no LinkedIn account.
# Meet approved this robots.txt exception on 3 Dec 2026 (collector/linkedin_jobspy.json).
#
# Optional: export LINKEDIN_JOBSPY_PROXY=http://host:port before running to route LinkedIn requests through a
# proxy. It is unset by default; leave it unset unless you have a reason to use one.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  printf 'Usage: bash scripts/setup_linkedin_refresh.sh PROJECT_ID [REGION]\n' >&2
  exit 2
fi

project="$1"
region="${2:-us-central1}"
full_job="${FEED_FULL_JOB:-job-ai-feed-refresh}"
linkedin_job="${LINKEDIN_FEED_JOB:-job-ai-feed-linkedin}"
trigger="${LINKEDIN_TRIGGER:-job-ai-feed-linkedin}"
# Minute 35 of 01:35, 04:35, ... IST: clear of the full run (every 3 hours at :00) and the quick run (:50).
schedule="${LINKEDIN_SCHEDULE:-35 1-22/3 * * *}"
timezone="${SCHEDULE_TIMEZONE:-Asia/Kolkata}"
scheduler="job-copilot-scheduler@${project}.iam.gserviceaccount.com"

image=$(gcloud run jobs describe "$full_job" --project "$project" --region "$region" \
  --format 'value(spec.template.spec.template.spec.containers[0].image)')
account=$(gcloud run jobs describe "$full_job" --project "$project" --region "$region" \
  --format 'value(spec.template.spec.template.spec.serviceAccountName)')
[ -n "$image" ] && [ -n "$account" ] || { printf 'Could not read %s. Create the full job first.\n' "$full_job" >&2; exit 1; }

env_vars="FEED_BUCKET=${project}-job-ai-feed,LINKEDIN_DEADLINE_SECONDS=1500"
if [ -n "${LINKEDIN_JOBSPY_PROXY:-}" ]; then
  env_vars="${env_vars},LINKEDIN_JOBSPY_PROXY=${LINKEDIN_JOBSPY_PROXY}"
fi
if gcloud run jobs describe "$linkedin_job" --project "$project" --region "$region" >/dev/null 2>&1; then
  verb=update   # --set-env-vars replaces every variable, so an unset proxy is removed
else
  verb=create
fi
gcloud run jobs "$verb" "$linkedin_job" --project "$project" --region "$region" \
  --image "$image" --service-account "$account" --tasks 1 --max-retries 0 --task-timeout 2400 \
  --command python --args=-m,tools.refresh_linkedin_feed \
  --set-env-vars "$env_vars"

gcloud run jobs add-iam-policy-binding "$linkedin_job" --project "$project" --region "$region" \
  --member "serviceAccount:$scheduler" --role roles/run.invoker

uri="https://run.googleapis.com/v2/projects/${project}/locations/${region}/jobs/${linkedin_job}:run"
if gcloud scheduler jobs describe "$trigger" --project "$project" --location "$region" >/dev/null 2>&1; then
  sverb=update
else
  sverb=create
fi
gcloud scheduler jobs "$sverb" http "$trigger" --project "$project" --location "$region" \
  --schedule "$schedule" --time-zone "$timezone" --http-method POST --uri "$uri" \
  --oauth-service-account-email "$scheduler"

printf '\nLinkedIn job: %s, schedule "%s" (%s).\n' "$linkedin_job" "$schedule" "$timezone"
printf 'Run it once now: gcloud run jobs execute %s --project %s --region %s\n' "$linkedin_job" "$project" "$region"
