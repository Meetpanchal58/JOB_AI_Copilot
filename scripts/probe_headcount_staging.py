"""Audit the authenticated Headcount Labs catalog from an authorized Cloud Shell."""
import argparse
import datetime as dt
import json
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

COMPANIES = (
    "S&P Global", "Morningstar", "LSEG", "Mondelez", "DBS Bank", "Baker Hughes",
    "IQVIA", "ISS STOXX", "Kantar", "M&G", "Maersk", "PwC", "LexisNexis",
    "Trafigura", "General Mills", "Deutsche Bank",
)
# Mumbai is a substring match, including Navi Mumbai. Thane is separate.
CITIES = ("Mumbai", "Thane")


def value(field):
    return field.get("value") if isinstance(field, dict) else field


def safe_url(field):
    url = value(field)
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname and not parts.username:
        return parts._replace(query="", fragment="").geturl()
    return None


def summarize(job):
    return {
        "job_id": job["job_id"],
        "title": value(job.get("title")),
        "locations": [value(location) for location in job.get("locations", [])],
        "description_chars": len(value(job.get("description")) or ""),
        "postings": [
            {
                "source": posting.get("source"),
                "source_posting_id": posting.get("source_posting_id"),
                "posted_at": value(posting.get("source_posted_at")),
                "posting_url": safe_url(posting.get("posting_url")),
                "application_url": safe_url(posting.get("application_url")),
            }
            for posting in job.get("postings", [])
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts-only", action="store_true")
    args = parser.parse_args()
    key = subprocess.check_output([
        "gcloud", "secrets", "versions", "access", "latest",
        "--project=job-ai-copilot", "--secret=headcount-labs-api-key",
    ], text=True).strip()
    if not key:
        raise SystemExit("Secret is empty.")
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).isoformat(timespec="seconds")
    remaining = 100
    next_request = 0.0

    def request(path, params):
        nonlocal next_request
        time.sleep(max(0, next_request - time.monotonic()))
        next_request = time.monotonic() + 1.2
        req = Request(
            "https://api.headcountlabs.com/v1/jobs" + path + "?" + urlencode(params),
            headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
        )
        try:
            with urlopen(req, timeout=30) as response:
                return json.load(response), {
                    header: response.headers.get(header)
                    for header in ("X-Data-Records-Charged", "X-Data-Records-Remaining",
                                   "X-Data-Requests-Remaining")
                }
        except HTTPError as error:
            retry = error.headers.get("Retry-After", "absent")
            raise SystemExit(f"HTTP {error.code}, Retry-After {retry}, scope {params['company']}/{params['city']}")
        except (URLError, TimeoutError):
            raise SystemExit(f"Connection failure for {params['company']}/{params['city']}")

    for company in COMPANIES:
        for city in CITIES:
            filters = dict(company=company, country="IN", city=city, active="true", posted_since=since)
            count, headers = request("/count", filters)
            observed = count["count"]
            print(json.dumps({"company": company, "city_query": city, "since": since,
                              "catalog_count": observed, "quota": headers}), flush=True)
            if args.counts_only or not observed or not remaining:
                continue
            cursor = None
            seen_cursors = set()
            seen_jobs = set()
            while remaining:
                params = dict(filters, limit=min(25, remaining))
                if cursor:
                    params["cursor"] = cursor
                page, headers = request("", params)
                jobs = page["data"]
                remaining -= len(jobs)
                if any(job["job_id"] in seen_jobs for job in jobs):
                    raise SystemExit(f"Repeated job ID across pages for {company}/{city}")
                seen_jobs.update(job["job_id"] for job in jobs)
                cursor = page.get("next_cursor")
                print(json.dumps({"company": company, "city_query": city, "jobs": [summarize(job) for job in jobs],
                                  "snapshot": page.get("snapshot_watermark"), "quota": headers}), flush=True)
                if not cursor:
                    break
                if not jobs or cursor in seen_cursors:
                    raise SystemExit(f"Pagination stalled for {company}/{city}")
                seen_cursors.add(cursor)
            print(json.dumps({"company": company, "city_query": city, "unique_api_ids": len(seen_jobs),
                              "pagination_exhausted": not cursor, "matches_prior_count": len(seen_jobs) == observed,
                              "probe_record_budget_remaining": remaining}), flush=True)


if __name__ == "__main__":
    main()
