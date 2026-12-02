#!/usr/bin/env bash
# Run the normal collector for blocked Workday sources on a Linux desktop.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

state_dir="${WORKDAY_LOCAL_DIR:-private/workday-local}"
mkdir -p "$state_dir"
exec 9>"$state_dir/refresh.lock"
if ! flock -n 9; then
  echo "A local Workday refresh is already running." >&2
  exit 1
fi

if [[ $# -eq 0 ]]; then
  set -- "S&P Global" "Morningstar" "LSEG" "Mondelez" "DBS Bank" "Baker Hughes" \
    "IQVIA" "ISS STOXX" "Kantar" "M&G Global Services" "Maersk" "PwC" \
    "RELX / LexisNexis" "Trafigura" "General Mills" "Deutsche Bank"
fi

selection=()
for company in "$@"; do
  selection+=(--select-company "$company")
done
run_dir=$(mktemp -d "$state_dir/run.XXXXXX")
trap 'rm -rf -- "$run_dir"' EXIT

HEADCOUNT_LABS_STAGING=0 "${PYTHON_BIN:-python3}" -m collector.collector \
  "${selection[@]}" --mode full --days 7 --workers 1 \
  --previous "$state_dir/status.json" --status "$run_dir/status.json" \
  --robots-cache "$state_dir/robots.json" --rate-state "$state_dir/rates.json" \
  --detail-cache "$state_dir/details.json" > "$run_dir/jobs.jsonl"

mv "$run_dir/jobs.jsonl" "$state_dir/jobs.jsonl"
mv "$run_dir/status.json" "$state_dir/status.json"
printf 'Local job records and source audit saved in %s\n' "$state_dir"
