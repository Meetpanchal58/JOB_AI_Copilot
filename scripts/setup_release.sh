#!/usr/bin/env bash
# Authorize the repository's main-branch release workflow in an existing deployment.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then
  printf 'Usage: bash scripts/setup_release.sh PROJECT_ID [REGION] [GITHUB_OWNER/REPO]\n' >&2
  exit 2
fi

project="$1"
region="${2:-us-central1}"
repo="${3:-Meetpanchal58/JOB_AI_Copilot}"
pool=job-ai-github
provider=main-release
publisher="job-copilot-publish@${project}.iam.gserviceaccount.com"
builder="job-copilot-build@${project}.iam.gserviceaccount.com"

for command in gcloud gh; do
  if ! command -v "$command" >/dev/null; then
    printf 'Run this in Cloud Shell with gcloud and the GitHub CLI installed.\n' >&2
    exit 1
  fi
done
repo_info=$(gh api "repos/$repo" --jq '[.full_name, .id, .owner.id] | @tsv')
IFS=$'\t' read -r repo repo_id owner_id <<< "$repo_info"
project_number=$(gcloud projects describe "$project" --format 'value(projectNumber)')
gcloud run services describe job-ai-copilot --project "$project" --region "$region" --format 'value(metadata.name)'
collector=$(gcloud run jobs describe job-ai-feed-refresh --project "$project" --region "$region" \
  --format 'value(spec.template.spec.template.spec.serviceAccountName)')
collector="${collector:-${project_number}-compute@developer.gserviceaccount.com}"

gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project "$project"
if ! gcloud iam service-accounts describe "$publisher" --project "$project" >/dev/null 2>&1; then
  gcloud iam service-accounts create job-copilot-publish --project "$project"
fi

if ! gcloud iam workload-identity-pools describe "$pool" --project "$project" --location global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create "$pool" --project "$project" --location global \
    --display-name 'Job AI GitHub releases'
fi

mapping='google.subject=assertion.sub,attribute.repository_id=assertion.repository_id,attribute.repository_owner_id=assertion.repository_owner_id,attribute.ref=assertion.ref,attribute.workflow_ref=assertion.workflow_ref'
condition="assertion.repository_id == '$repo_id' && assertion.repository_owner_id == '$owner_id' && assertion.ref == 'refs/heads/main' && assertion.workflow_ref == '$repo/.github/workflows/cloud-run.yml@refs/heads/main'"
provider_args=("$provider" --project "$project" --location global --workload-identity-pool "$pool"
  --issuer-uri https://token.actions.githubusercontent.com --attribute-mapping "$mapping" --attribute-condition "$condition")
if gcloud iam workload-identity-pools providers describe "$provider" --project "$project" --location global \
    --workload-identity-pool "$pool" >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers update-oidc "${provider_args[@]}"
else
  gcloud iam workload-identity-pools providers create-oidc "${provider_args[@]}"
fi

pool_resource="projects/$project_number/locations/global/workloadIdentityPools/$pool"
gcloud iam service-accounts add-iam-policy-binding "$publisher" --project "$project" \
  --role roles/iam.workloadIdentityUser --member "principalSet://iam.googleapis.com/$pool_resource/attribute.repository_id/$repo_id"

for role in roles/cloudbuild.builds.editor roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding "$project" --role "$role" --member "serviceAccount:$publisher" --condition=None
done
for role in roles/storage.objectUser roles/storage.legacyBucketReader; do
  gcloud storage buckets add-iam-policy-binding "gs://${project}-job-ai-build" --project "$project" \
    --role "$role" --member "serviceAccount:$publisher"
done
gcloud iam service-accounts add-iam-policy-binding "$builder" --project "$project" \
  --role roles/iam.serviceAccountUser --member "serviceAccount:$publisher"

gcloud run jobs add-iam-policy-binding job-ai-feed-refresh --project "$project" --region "$region" \
  --role roles/run.developer --member "serviceAccount:$builder"
gcloud iam service-accounts add-iam-policy-binding "$collector" --project "$project" \
  --role roles/iam.serviceAccountUser --member "serviceAccount:$builder"

gh variable set GCP_RELEASE_PROJECT --repo "$repo" --body "$project"
gh variable set GCP_RELEASE_REGION --repo "$repo" --body "$region"
gh variable set GCP_RELEASE_ACCOUNT --repo "$repo" --body "$publisher"
gh variable set GCP_RELEASE_PROVIDER --repo "$repo" --body "$pool_resource/providers/$provider"

printf '\nOpen https://github.com/%s/actions/workflows/cloud-run.yml and run Release to Cloud Run on main.\n' "$repo"
