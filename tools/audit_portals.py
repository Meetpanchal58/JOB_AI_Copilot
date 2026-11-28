"""Run a read-only, robots-checked audit of configured career sources."""

import argparse
from contextlib import redirect_stdout
import datetime as dt
import json
from io import StringIO
from pathlib import Path

from collector import collector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--deadline", type=float, default=1200)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    companies = json.loads(Path(collector.CONFIG).read_text(encoding="utf-8"))["companies"]
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    collector.install_portal_policy()

    output = StringIO()
    with redirect_stdout(output):
        statuses = collector.collect(args.days, workers=args.workers, deadline=args.deadline)
    descriptions = {}
    observed_requisitions = set()
    duplicate_rows = 0
    for line in output.getvalue().split("\n"):
        if line:
            job = json.loads(line)
            identity = (job["company"].casefold(), job["reqId"])
            duplicate_rows += identity in observed_requisitions
            observed_requisitions.add(identity)
            if job.get("descriptionText") and not job.get("detailPending"):
                name = job["company"]
                descriptions[name] = descriptions.get(name, 0) + 1
    rows = []
    for company in companies:
        if not company.get("enabled", True):
            continue
        name = company["name"]
        status = statuses[name]
        observed = status["listed"] > 0 or status["state"] == "empty"
        rows.append({
            "company": name,
            "configured_career_url": company.get("career_url"),
            "configured_host": company.get("host"),
            "configured_adapter": company["type"],
            "verified_official_career_url": None,
            "ats_provider": None,
            "extraction_method": company["type"] if observed else None,
            "listings_observed": status["listed"] if observed else None,
            "india_or_eligible_remote_listings": None,
            "target_location_candidates": status["in_cities"] if observed else None,
            "candidate_jobs_extracted": status["kept"] if observed else None,
            "relevant_jobs_extracted": None,
            "jobs_with_descriptions": descriptions.get(name, 0) if observed else None,
            "pagination_complete": None,
            "validation_status": status["state"],
            "failure_reason": status["error"],
            "last_successful_validation_at": None,
        })
    report = {
        "started_at": started,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "days": args.days,
        "scope": "Automated extraction observations. Official URL ownership, pagination and job details require independent validation.",
        "collector_coverage": collector.coverage(statuses),
        "duplicate_company_requisition_rows": duplicate_rows,
        "candidate_rows_observed": len(observed_requisitions) + duplicate_rows,
        "relevance_evaluation": "Not measured. Collector candidates require downstream profile evaluation.",
        "companies": rows,
        "disabled_expansion_companies": [c["name"] for c in companies if not c.get("enabled", True)],
    }
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
