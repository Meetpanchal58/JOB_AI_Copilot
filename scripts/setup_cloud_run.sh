#!/usr/bin/env bash
# Provision the dashboard in a billing-enabled GCP project.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  printf 'Usage: bash scripts/setup_cloud_run.sh PROJECT_ID [REGION]\n' >&2
  exit 2
fi
if ! command -v gcloud >/dev/null; then
  printf 'Install the Google Cloud CLI or run this from Google Cloud Shell.\n' >&2
  exit 1
fi

project="$1"
region="${2:-us-central1}"
service=job-ai-copilot
runtime="job-copilot-run@${project}.iam.gserviceaccount.com"
builder="job-copilot-build@${project}.iam.gserviceaccount.com"
feed_bucket="${project}-job-ai-feed"
source_bucket="${project}-job-ai-build"

gcloud services enable artifactregistry.googleapis.com cloudbuild.googleapis.com cloudresourcemanager.googleapis.com \
  iap.googleapis.com iam.googleapis.com logging.googleapis.com run.googleapis.com storage.googleapis.com --project "$project"

project_number=$(gcloud projects describe "$project" --format 'value(projectNumber)')
if [[ ! "$project_number" =~ ^[0-9]+$ ]]; then
  printf 'Could not resolve the GCP project number for %s.\n' "$project" >&2
  exit 1
fi
gcloud beta services identity create --service cloudbuild.googleapis.com --project "$project" --quiet
gcloud projects add-iam-policy-binding "$project" \
  --member "serviceAccount:service-${project_number}@gcp-sa-cloudbuild.iam.gserviceaccount.com" \
  --role roles/cloudbuild.serviceAgent --condition=None

for account in "$runtime" "$builder"; do
  if ! gcloud iam service-accounts describe "$account" --project "$project" >/dev/null 2>&1; then
    gcloud iam service-accounts create "${account%%@*}" --project "$project"
  fi
done

if ! gcloud artifacts repositories describe "$service" --project "$project" --location "$region" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$service" --project "$project" --location "$region" --repository-format docker
fi

for bucket in "$feed_bucket" "$source_bucket"; do
  if ! gcloud storage buckets describe "gs://$bucket" --project "$project" >/dev/null 2>&1; then
    gcloud storage buckets create "gs://$bucket" --project "$project" --location "$region" \
      --uniform-bucket-level-access --public-access-prevention
  fi
done

gcloud storage buckets add-iam-policy-binding "gs://$feed_bucket" --project "$project" \
  --member "serviceAccount:$runtime" --role roles/storage.objectViewer
gcloud storage buckets add-iam-policy-binding "gs://$source_bucket" --project "$project" \
  --member "serviceAccount:$builder" --role roles/storage.objectViewer
gcloud artifacts repositories add-iam-policy-binding "$service" --project "$project" --location "$region" \
  --member "serviceAccount:$builder" --role roles/artifactregistry.writer
gcloud projects add-iam-policy-binding "$project" --member "serviceAccount:$builder" \
  --role roles/logging.logWriter --condition=None
gcloud iam service-accounts add-iam-policy-binding "$runtime" --project "$project" \
  --member "serviceAccount:$builder" --role roles/iam.serviceAccountUser

if gcloud run services describe "$service" --project "$project" --region "$region" >/dev/null 2>&1; then
  printf 'Cloud Run service already exists. Cloud Build can roll out later images.\n'
else
  build_id=$(gcloud builds submit . --project "$project" --region "$region" \
    --config cloudbuild.yaml --service-account "projects/$project/serviceAccounts/$builder" \
    --gcs-source-staging-dir "gs://$source_bucket/source" \
    --substitutions "_REGION=$region,_DEPLOY=false" --suppress-logs --format 'value(id)')
  if [ -z "$build_id" ]; then
    printf 'Cloud Build did not return a build ID. Check the build history.\n' >&2
    exit 1
  fi
  image="${region}-docker.pkg.dev/${project}/${service}/dashboard:${build_id}"
  gcloud run deploy "$service" --project "$project" --region "$region" --image "$image" \
    --service-account "$runtime" --no-allow-unauthenticated --invoker-iam-check \
    --execution-environment gen2 --port 8080 --memory 512Mi --cpu 1 --cpu-boost \
    --add-volume "name=feed,type=cloud-storage,bucket=$feed_bucket,readonly=true" \
    --add-volume-mount "volume=feed,mount-path=/feed"
fi

gcloud run services add-iam-policy-binding "$service" --project "$project" --region "$region" \
  --member "serviceAccount:$builder" --role roles/run.developer

url=$(gcloud run services describe "$service" --project "$project" --region "$region" --format 'value(status.url)')
printf '\nDashboard: %s\nFeed bucket: gs://%s\nBuild service account: %s\n' "$url" "$feed_bucket" "$builder"
printf 'In Cloud Run, enable Identity-Aware Proxy for this service and grant your Google account IAP access.\n'
