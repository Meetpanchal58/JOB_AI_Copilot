#!/usr/bin/env bash
set -euo pipefail
project="${1:?Usage: bash scripts/enable_automatic_jd_review.sh PROJECT_ID REGION MODEL}"
region="${2:-us-central1}"
model="${3:?Specify an available OpenAI model}"
account="job-copilot-collector@${project}.iam.gserviceaccount.com"
secret=job-ai-llm-key
gcloud services enable secretmanager.googleapis.com --project "$project"
if ! gcloud secrets describe "$secret" --project "$project" >/dev/null 2>&1; then
  read -rsp "OpenAI API key: " key
  printf '\n'
  test -n "$key"
  printf '%s' "$key" | gcloud secrets create "$secret" --project "$project" --replication-policy automatic --data-file=-
  unset key
fi
gcloud secrets add-iam-policy-binding "$secret" --project "$project" --member "serviceAccount:$account" --role roles/secretmanager.secretAccessor
gcloud run jobs update job-ai-feed-refresh --project "$project" --region "$region" \
  --update-secrets "OPENAI_API_KEY=$secret:latest" \
  --update-env-vars "JD_LLM_MODEL=$model,JD_MONTHLY_CALL_LIMIT=1000,JD_MAX_CALLS_PER_RUN=20"
printf 'Automatic JD review enabled. Monthly limit is a request-count limit, not a guaranteed dollar cap.\n'
