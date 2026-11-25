#!/usr/bin/env bash
# Build the collector image and prepare its service accounts.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  printf 'Usage: bash scripts/prepare_feed_job.sh PROJECT_ID [REGION]\n' >&2
  exit 2
fi

project="$1"
region="${2:-us-central1}"
collector="job-copilot-collector@${project}.iam.gserviceaccount.com"
scheduler="job-copilot-scheduler@${project}.iam.gserviceaccount.com"
builder="job-copilot-build@${project}.iam.gserviceaccount.com"

gcloud services enable cloudscheduler.googleapis.com --project "$project"
for account in "$collector" "$scheduler"; do
  if ! gcloud iam service-accounts describe "$account" --project "$project" >/dev/null 2>&1; then
    gcloud iam service-accounts create "${account%%@*}" --project "$project"
  fi
done

gcloud storage buckets add-iam-policy-binding "gs://${project}-job-ai-feed" --project "$project" \
  --member "serviceAccount:$collector" --role roles/storage.objectUser

gcloud builds submit . --project "$project" --region "$region" --config collector/cloudbuild.yaml \
  --service-account "projects/$project/serviceAccounts/$builder" \
  --gcs-source-staging-dir "gs://${project}-job-ai-build/source" \
  --substitutions "_REGION=$region" --suppress-logs

printf '\nCollector image: %s-docker.pkg.dev/%s/job-ai-copilot/feed-collector:latest\n' "$region" "$project"
printf 'Cloud Run job service account: %s\n' "$collector"
printf 'Cloud Scheduler service account: %s\n' "$scheduler"
