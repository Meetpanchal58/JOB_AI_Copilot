"""Run a read-only, robots-checked audit of configured career sources."""

import argparse
from contextlib import redirect_stdout
import datetime as dt
import json
from io import StringIO
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import BaseHandler, build_opener, install_opener

from collector import collector
from collector.portal_probe import NoRedirect, PROBE_AGENT, read_robots


class RobotsPolicy(BaseHandler):
    def __init__(self):
        self.rules = {}

    def https_request(self, request):
        url = request.full_url
        origin = f"https://{urlsplit(url).netloc}"
        if origin not in self.rules:
            try:
                self.rules[origin] = read_robots(origin)
            except OSError as error:
                raise collector.PortalRestricted(f"robots.txt unavailable for {origin}: {error}") from error
        if not self.rules[origin].can_fetch(PROBE_AGENT, url):
            raise collector.PortalRestricted(f"robots.txt excludes {urlsplit(url).path} on {origin}")
        return request

    def http_request(self, request):
        raise collector.PortalRestricted("Insecure portal request")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--deadline", type=float, default=1200)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    companies = json.loads(Path(collector.CONFIG).read_text(encoding="utf-8"))["companies"]
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    install_opener(build_opener(RobotsPolicy(), NoRedirect()))

    output = StringIO()
    with redirect_stdout(output):
        statuses = collector.collect(args.days, workers=args.workers, deadline=args.deadline)
    descriptions = {}
    for line in output.getvalue().split("\n"):
        if line:
            job = json.loads(line)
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
            "relevant_jobs_extracted": status["kept"] if observed else None,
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
        "companies": rows,
        "disabled_expansion_companies": [c["name"] for c in companies if not c.get("enabled", True)],
    }
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
