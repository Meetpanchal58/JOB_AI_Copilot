#!/usr/bin/env bash
set -euo pipefail
project="${1:?Usage: bash scripts/enable_automatic_jd_review.sh PROJECT_ID REGION MODEL INPUT_USD_PER_MILLION OUTPUT_USD_PER_MILLION}"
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
  --update-env-vars "JD_LLM_MODEL=$model,JD_MONTHLY_BUDGET_USD=5,JD_INPUT_USD_PER_MILLION=${4:?Specify input price per million tokens},JD_OUTPUT_USD_PER_MILLION=${5:?Specify output price per million tokens}"
printf 'Automatic JD review enabled. Budget uses configured token prices and conservative reservations; verify prices before enabling.\n'
