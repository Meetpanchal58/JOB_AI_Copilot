#!/usr/bin/env bash
set -euo pipefail
project="${1:?Usage: bash scripts/enable_manual_refresh.sh PROJECT_ID [REGION]}"
region="${2:-us-central1}"
runtime="job-copilot-run@${project}.iam.gserviceaccount.com"
gcloud run jobs add-iam-policy-binding job-ai-feed-refresh --project "$project" --region "$region" --member "serviceAccount:$runtime" --role roles/run.invoker
gcloud run jobs add-iam-policy-binding job-ai-feed-refresh --project "$project" --region "$region" --member "serviceAccount:$runtime" --role roles/run.viewer
gcloud run services update job-ai-copilot --project "$project" --region "$region" --update-env-vars "FEED_REFRESH_PROJECT=$project,FEED_REFRESH_REGION=$region"
