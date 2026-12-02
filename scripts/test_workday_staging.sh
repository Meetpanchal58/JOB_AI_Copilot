#!/usr/bin/env bash
# Run the PR smoke test on the existing isolated staging job.
set -euo pipefail
cd "$(dirname "$0")/.."

project=job-ai-copilot
region=us-central1
job=job-ai-feed-refresh-staging
bucket=job-ai-copilot-feed-staging
tag=$(git rev-parse --short HEAD)
image="$region-docker.pkg.dev/$project/job-ai-copilot/feed-collector-staging:$tag"
env_updates="FEED_BUCKET=$bucket,FEED_MODE=full,FEED_DAYS=7,FEED_WORKERS=4,FEED_AUDIT=1,JD_MONTHLY_BUDGET_USD=0"
headcount_enabled=0
secret_updates=()
if [[ ${1:-} == --headcount && $# -eq 1 ]]; then
  gcloud secrets describe headcount-labs-api-key --project="$project" >/dev/null
  headcount_enabled=1
  secret_updates=(--update-secrets=HEADCOUNT_LABS_API_KEY=headcount-labs-api-key:latest)
elif [[ $# -ne 0 ]]; then
  echo "Usage: $0 [--headcount]" >&2
  exit 2
fi

gcloud run jobs describe "$job" --project="$project" --region="$region" >/dev/null
gcloud storage buckets describe "gs://$bucket" >/dev/null

gcloud builds submit . --project="$project" --region="$region" \
  --config=collector/cloudbuild.staging.yaml \
  --service-account="projects/$project/serviceAccounts/job-copilot-build@$project.iam.gserviceaccount.com" \
  --gcs-source-staging-dir="gs://$project-job-ai-build/staging-source" \
  --substitutions="_IMAGE=$image"

gcloud run jobs update "$job" --project="$project" --region="$region" \
  --image="$image" \
  --update-env-vars="$env_updates,HEADCOUNT_LABS_STAGING=$headcount_enabled" "${secret_updates[@]}"

gcloud run jobs execute "$job" --project="$project" --region="$region" --wait
