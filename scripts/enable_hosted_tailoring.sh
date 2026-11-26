#!/usr/bin/env bash
# Turn on resume tailoring for the hosted dashboard. See docs/HOSTED_FEATURES.md.
#   bash scripts/enable_hosted_tailoring.sh PROJECT_ID REGION path/to/base_resume.json [path/to/applicant_profile.json]
# Optional LLM help: set LLM_MODEL (and LLM_BASE_URL for a non-OpenAI endpoint) first. The script then asks for
# the API key without echoing it and stores it in Secret Manager.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
  printf 'Usage: bash scripts/enable_hosted_tailoring.sh PROJECT_ID REGION BASE_RESUME_JSON [PROFILE_JSON]\n' >&2
  exit 2
fi
project="$1"
region="$2"
resume="$3"
profile="${4:-}"
service=job-ai-copilot
runtime="job-copilot-run@${project}.iam.gserviceaccount.com"

python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d.get("skills"), list) and d["skills"], "no skills section"' "$resume"

gcloud services enable secretmanager.googleapis.com --project "$project"

# Create the secret on first use, then add the file as a new version.
put_secret() {
  local name="$1" file="$2"
  if ! gcloud secrets describe "$name" --project "$project" >/dev/null 2>&1; then
    gcloud secrets create "$name" --project "$project" --replication-policy automatic
  fi
  gcloud secrets versions add "$name" --project "$project" --data-file "$file"
  gcloud secrets add-iam-policy-binding "$name" --project "$project" \
    --member "serviceAccount:$runtime" --role roles/secretmanager.secretAccessor >/dev/null
}

put_secret job-ai-base-resume "$resume"
env_vars="HOSTED_TAILORING=true,HOSTED_RESUME_FILE=/secrets/resume/base_resume.json"
secrets="/secrets/resume/base_resume.json=job-ai-base-resume:latest"

if [ -n "$profile" ]; then
  put_secret job-ai-applicant-profile "$profile"
  env_vars="$env_vars,HOSTED_PROFILE_FILE=/secrets/profile/applicant_profile.json"
  secrets="$secrets,/secrets/profile/applicant_profile.json=job-ai-applicant-profile:latest"
fi

if [ -n "${LLM_MODEL:-}" ]; then
  read -rsp 'LLM API key (input hidden, leave empty for a keyless local endpoint): ' key
  printf '\n'
  env_vars="$env_vars,LLM_MODEL=$LLM_MODEL"
  [ -n "${LLM_BASE_URL:-}" ] && env_vars="$env_vars,LLM_BASE_URL=$LLM_BASE_URL"
  if [ -n "$key" ]; then
    tmp=$(mktemp)
    trap 'rm -f "$tmp"' EXIT
    printf '%s' "$key" > "$tmp"
    put_secret job-ai-llm-key "$tmp"
    secrets="$secrets,OPENAI_API_KEY=job-ai-llm-key:latest"
  fi
fi

gcloud run services update "$service" --project "$project" --region "$region" \
  --memory 1Gi --cpu-boost --timeout 120 --update-env-vars "$env_vars" --update-secrets "$secrets"

printf '\nResume tailoring is on. Reload the dashboard: each job now has a "Tailor resume" button.\n'
