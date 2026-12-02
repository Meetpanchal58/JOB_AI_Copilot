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

gcloud run jobs describe "$job" --project="$project" --region="$region" >/dev/null
gcloud storage buckets describe "gs://$bucket" >/dev/null

gcloud builds submit . --project="$project" --region="$region" \
  --config=collector/cloudbuild.staging.yaml \
  --service-account="projects/$project/serviceAccounts/job-copilot-build@$project.iam.gserviceaccount.com" \
  --gcs-source-staging-dir="gs://$project-job-ai-build/staging-source" \
  --substitutions="_IMAGE=$image"

gcloud run jobs update "$job" --project="$project" --region="$region" \
  --image="$image" \
  --update-env-vars="FEED_BUCKET=$bucket,FEED_MODE=full,FEED_DAYS=7,FEED_WORKERS=4,FEED_AUDIT=1,JD_MONTHLY_BUDGET_USD=0"

gcloud run jobs execute "$job" --project="$project" --region="$region" --wait
