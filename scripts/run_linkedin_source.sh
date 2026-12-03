#!/usr/bin/env bash
# Run only the LinkedIn source by hand.
#   bash scripts/run_linkedin_source.sh --dry-run          # print the roles it would add; publishes nothing
#   FEED_BUCKET=<project>-job-ai-feed bash scripts/run_linkedin_source.sh   # merge into the feed bucket
# Guest endpoint only, no LinkedIn login or cookie. Set LINKEDIN_JOBSPY_PROXY only if you want a proxy.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python -m tools.refresh_linkedin_feed "$@"
