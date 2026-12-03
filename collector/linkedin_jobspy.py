#!/usr/bin/env python3
"""LinkedIn source for the role feed, read through python-jobspy's guest endpoint.

This source is separate from the career-site adapters in collector.py because it runs on its own schedule
(every three hours) and does not go through RobotsPolicy: linkedin.com's robots.txt does not cover these paths,
and Meet approved this one exception on 3 Dec 2026 (see ``robots_exception`` in linkedin_jobspy.json).

Rules this module keeps:
  - Guest endpoint only. No login, no LinkedIn cookie or session, ever; jobspy's session clears cookies on every
    request and nothing here reads a cookie or credential.
  - 3-5 s between requests, the first few pages per search term only, a small cap on job-page reads.
  - HTTP 429 is waited out a limited number of times, then the run stops early and reports ``partial``
    (``blocked`` when nothing was read). It never raises out of ``collect``.
  - Optional proxy through LINKEDIN_JOBSPY_PROXY, unset by default.

Usage
  python3 -m collector.linkedin_jobspy [--feed jobs.json] [--status status.json] > linkedin.jsonl
      Prints one JSON line per role in the feed's job stub format (source "LinkedIn").
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import re
import sys
import time
from pathlib import Path

try:
    from .locations import location_ok
except ImportError:  # Direct script invocation
    from locations import location_ok

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "linkedin_jobspy.json"
REGISTRY = HERE / "ats_config.json"
PROXY_ENV = "LINKEDIN_JOBSPY_PROXY"
DEADLINE_ENV = "LINKEDIN_DEADLINE_SECONDS"
SOURCE_TYPE = "linkedin_jobspy"
JOBS_PER_PAGE = 10


def log(message):
    print(f"[linkedin] {message}", file=sys.stderr, flush=True)


def load_config(path=CONFIG):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_rate_limited(message):
    return bool(message) and bool(re.search(r"\b429\b", str(message)))


class JobspyLinkedIn:
    """Thin wrapper over jobspy's LinkedIn scraper. Tests replace it with a fake that has the same two methods."""

    def __init__(self, delay=(3, 5), proxy=None):
        from jobspy.linkedin import LinkedIn
        from jobspy.model import ScraperInput, Site

        self._linkedin, self._input_model, self._site = LinkedIn, ScraperInput, Site
        self.delay = tuple(delay)
        self.proxies = [proxy] if proxy else []
        self._detail_scraper = None

    def _input(self, **fields):
        return self._input_model(site_name=[self._site.LINKEDIN], proxies=self.proxies,
                                 description_format="markdown", **fields)

    def search(self, term, location, company_ids, hours_old, results):
        """One guest search, paged by jobspy with our delay. Returns (rows, error message or None)."""
        scraper = self._linkedin()
        scraper.delay = self.delay
        posts = scraper.scrape(self._input(search_term=term, location=location,
                                           linkedin_company_ids=list(company_ids), hours_old=hours_old,
                                           results_wanted=results))
        return [_post_row(post) for post in posts], scraper.error

    def details(self, job_id):
        """The public job page's description and criteria. Returns (fields, error message or None)."""
        if self._detail_scraper is None:
            from jobspy.linkedin.constant import headers
            from jobspy.util import RequestsRotating, create_session

            scraper = self._linkedin()
            scraper.scraper_input = self._input(fetch_description=True)
            scraper.session = create_session(RequestsRotating(self.proxies or None, clear_cookies=True),
                                             scraper.scraper_input, headers)
            self._detail_scraper = scraper
        scraper = self._detail_scraper
        before = len(scraper.warnings)
        fields = scraper._fetch_details(str(job_id))
        problems = scraper.warnings[before:]
        return ({"description": fields.get("description"), "job_level": fields.get("job_level")},
                problems[-1] if problems else None)


def _post_row(post):
    location = post.location.display_location() if post.location else ""
    return {"id": str(post.id or "").removeprefix("li-"), "title": post.title, "company": post.company,
            "location": location, "is_remote": bool(post.is_remote),
            "date_posted": post.date_posted.isoformat() if post.date_posted else None,
            "job_url": post.job_url, "description": post.description, "job_level": post.job_level}


# ---------------------------------------------------------------- matching helpers
_COMPANY_NOISE = re.compile(r"\b(?:ltd|limited|inc|co|corp|corporation|company|plc|llp|llc|pvt|private|india|"
                            r"the|group|and)\b")


def company_key(name):
    text = (name or "").casefold().replace("&", " and ")
    text = _COMPANY_NOISE.sub(" ", re.sub(r"[^a-z0-9& ]+", " ", text))
    return re.sub(r"\s+", "", text)


def title_tokens(title):
    text = re.sub(r"[^a-z0-9]+", " ", (title or "").casefold())
    text = re.sub(r"\b(?:mumbai|navi mumbai|thane|india|hybrid|remote|bangalore|bengaluru|hyderabad|pune|"
                  r"gurgaon|gurugram|chennai|noida)\b", " ", text)
    return frozenset(text.split())


def same_title(a, b):
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return False
    return ta == tb or len(ta & tb) / len(ta | tb) >= 0.8


def same_company(a, b):
    ka, kb = company_key(a), company_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long = sorted((ka, kb), key=len)
    return len(short) >= 4 and long.startswith(short)


def registry_names(path=REGISTRY):
    try:
        companies = json.loads(Path(path).read_text(encoding="utf-8"))["companies"]
    except (OSError, ValueError, KeyError):
        return {}
    return {c["name"]: bool(c.get("target")) for c in companies
            if isinstance(c, dict) and c.get("name") and not c.get("retired")}


def feed_company(name, registry):
    """The registry's spelling of a LinkedIn company name, so feed rows group with the career-site rows."""
    for known, target in registry.items():
        if same_company(name, known):
            return known, target
    return name, False


_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*)?(?:years?|yrs?)\b", re.I)


def experience_range(text):
    """Smallest stated experience requirement in a JD, as (min, max or None), or None when none is stated."""
    found = []
    for match in _YEARS.finditer(text or ""):
        window = (text[max(0, match.start() - 80):match.end() + 80]).casefold()
        if "experience" not in window and "exp" not in window:
            continue
        low = int(match.group(1))
        high = int(match.group(2)) if match.group(2) else None
        if low > 25 or (high is not None and high < low):
            continue
        found.append((low, high))
    return min(found, key=lambda pair: pair[0]) if found else None


def india_remote(row):
    text = f"{row.get('title', '')} {row.get('location', '')}".casefold()
    return bool(re.search(r"\bindia\b", text)) and bool(re.search(r"remote|work from home|\bwfh\b", text))


def in_scope(row):
    return location_ok(row.get("location")) or india_remote(row)


# ---------------------------------------------------------------- collect
def _batches(ids, size):
    ids = [int(i) for i in ids]
    return [ids[i:i + size] for i in range(0, len(ids), max(1, size))]


def _feed_index(feed_jobs):
    """Jobs the feed already has from other sources, for duplicate checks; and LinkedIn rows by reqId."""
    others, linkedin = [], {}
    for job in feed_jobs or ():
        if not isinstance(job, dict):
            continue
        if job.get("source") == "LinkedIn":
            linkedin[str(job.get("reqId"))] = job
        elif job.get("company") and job.get("title"):
            others.append((job["company"], job["title"]))
    return others, linkedin


def collect(config=None, feed_jobs=(), registry=None, client=None, sleep=time.sleep, clock=time.monotonic,
            today=None):
    """Read LinkedIn and return (roles, status). Never raises; problems are reported in ``status``."""
    config = config or load_config()
    exception = config.get("robots_exception") or {}
    status = {"type": SOURCE_TYPE, "listed": 0, "in_cities": 0, "kept": 0, "error": None, "requests": 0,
              "rate_limited": 0, "duplicates": 0, "excluded": 0, "details_read": 0, "separate_job": True,
              "robots_exception": (f"approved by {exception.get('approved_by')} on {exception.get('approved_on')}"
                                   if exception.get("approved") else "not approved")}
    roles = []
    started = clock()
    try:
        if config.get("enabled") is False:
            status["disabled"] = True
            status["error"] = "configured but not enabled"
        elif not (config.get("robots_exception") or {}).get("approved"):
            status["error"] = "blocked: robots.txt exception not approved in linkedin_jobspy.json"
        else:
            _collect(config, feed_jobs, registry, client, sleep, clock, started, status, roles,
                     today or dt.date.today())
    except Exception as error:  # A LinkedIn problem must never fail the feed refresh.
        status["error"] = f"{type(error).__name__}: {error}"
        log(f"stopped: {status['error']}")
    status["state"] = state_of(status)
    status["seconds"] = round(clock() - started, 1)
    status["checked_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return roles, status


def state_of(status):
    if status.get("disabled"):
        return "disabled"
    error = status.get("error")
    if error:
        if status["listed"] or status["kept"]:
            return "partial"
        return "blocked" if error.startswith("blocked") else "failed"
    if status.get("details_pending"):
        return "partial"
    return "ok" if status["listed"] else "empty"


def _collect(config, feed_jobs, registry, client, sleep, clock, started, status, roles, today):
    delay = tuple(config.get("delay_seconds", (3, 5)))
    backoff = list(config.get("backoff_seconds", (60, 180)))
    deadline = float(os.getenv(DEADLINE_ENV, config.get("deadline_seconds", 1500)))
    if client is None:
        proxy = os.getenv(PROXY_ENV) or None
        client = JobspyLinkedIn(delay=delay, proxy=proxy)
        if proxy:
            log(f"using the proxy from {PROXY_ENV}")
    registry = registry_names() if registry is None else registry
    include = re.compile(config.get("title_include") or ".", re.I)
    exclude = re.compile(config["title_exclude"], re.I) if config.get("title_exclude") else None
    excluded_companies = [company_key(name) for name in config.get("exclude_companies", [])]
    levels = {level.casefold() for level in config.get("level_exclude", [])}
    max_min_years = config.get("max_min_years", 4)
    results = int(config.get("pages_per_term", 3)) * JOBS_PER_PAGE
    others, linkedin_known = _feed_index(feed_jobs)
    cutoff = (today - dt.timedelta(hours=int(config.get("hours_old", 168)))).isoformat()

    def pace():
        sleep(random.uniform(*delay))

    def out_of_time():
        return clock() - started > deadline

    # 1. Searches: every company batch with every term, stopping on persistent 429s.
    seen, candidates, stopped, first = set(), [], None, True
    for batch in _batches(config["company_ids"], int(config.get("company_batch_size", 20))):
        for term in config["search_terms"]:
            if stopped:
                break
            if out_of_time():
                stopped = f"skipped remaining searches: time budget of {deadline:.0f}s reached"
                break
            attempt = 0
            while True:
                if not first:
                    pace()
                first = False
                status["requests"] += 1
                rows, error = client.search(term, config["location"], batch, config.get("hours_old", 168), results)
                fresh = [row for row in rows if row.get("id") and row["id"] not in seen]
                for row in fresh:
                    seen.add(row["id"])
                    candidates.append(row)
                status["listed"] += len(fresh)
                if not is_rate_limited(error):
                    if error:
                        status.setdefault("query_errors", []).append(f"{term}: {error}")
                    break
                status["rate_limited"] += 1
                if attempt >= len(backoff):
                    stopped = f"blocked: HTTP 429 from LinkedIn after {attempt} waits; remaining searches skipped"
                    break
                log(f"HTTP 429 on '{term}'; waiting {backoff[attempt]}s")
                sleep(backoff[attempt])
                attempt += 1
        if stopped:
            break

    # 2. Local filters: location scope, title NOT-list, IT services, duplicates of jobs already in the feed.
    kept = []
    for row in candidates:
        if not in_scope(row):
            continue
        status["in_cities"] += 1
        title, company = row.get("title") or "", row.get("company") or ""
        if (not include.search(title) or (exclude and exclude.search(title))
                or any(same_company(company, name) for name in excluded_companies if name)
                or (row.get("date_posted") and row["date_posted"] < cutoff)):
            status["excluded"] += 1
            continue
        if any(same_company(company, c) and same_title(title, t) for c, t in others):
            status["duplicates"] += 1
            continue
        kept.append(row)

    # 3. Job pages for the description (reused from the feed when it already has one), then JD filters.
    budget = int(config.get("max_details", 40))
    detail_stop = None
    for row in kept:
        known = linkedin_known.get(f"li-{row['id']}")
        if known and known.get("descriptionText"):
            row["description"] = row.get("description") or known["descriptionText"]
            row["detail_checked_at"] = known.get("detailCheckedAt")
            continue
        if row.get("description") or detail_stop or budget <= 0:
            continue
        if out_of_time():
            detail_stop = "time budget reached before every job page was read"
            continue
        attempt = 0
        while True:
            pace()
            status["requests"] += 1
            fields, error = client.details(row["id"])
            if not is_rate_limited(error):
                break
            status["rate_limited"] += 1
            if attempt >= len(backoff):
                detail_stop = "blocked: HTTP 429 on LinkedIn job pages; the rest keep a pending description"
                break
            sleep(backoff[attempt])
            attempt += 1
        budget -= 1
        if fields and fields.get("description"):
            status["details_read"] += 1
            row["description"] = fields["description"]
            row["job_level"] = fields.get("job_level") or row.get("job_level")
            row["detail_checked_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    for row in kept:
        level = (row.get("job_level") or "").casefold()
        years = experience_range(row.get("description") or "")
        if level in levels or (years and years[0] > max_min_years):
            status["excluded"] += 1
            continue
        company, target = feed_company(row["company"], registry)
        described = bool(row.get("description"))
        role = {"company": company, "target": target, "title": row["title"].strip(), "location": row["location"],
                "city": "Mumbai", "postedDate": row.get("date_posted"), "closingDate": None,
                "reqId": f"li-{row['id']}", "applyLink": row["job_url"], "descriptionText": row.get("description") or "",
                "source": "LinkedIn", "linkedinCompany": row["company"]}
        if years:
            role["experience"] = f"{years[0]}-{years[1]} yrs" if years[1] else f"{years[0]}+ yrs"
        if india_remote(row) and not location_ok(row["location"]):
            role["workMode"] = "Remote"
            role["remoteIndia"] = True
        if not role["postedDate"]:
            role["postingDateUnknown"] = True
        if described and row.get("detail_checked_at"):
            role["detailCheckedAt"] = row["detail_checked_at"]
        if not described:
            role["detailPending"] = True
            status["details_pending"] = status.get("details_pending", 0) + 1
        roles.append(role)
    status["kept"] = len(roles)
    errors = [message for message in (stopped, detail_stop) if message]
    if errors:
        status["error"] = "; ".join(errors)


def main(argv):
    feed_path = argv[argv.index("--feed") + 1] if "--feed" in argv else None
    status_path = argv[argv.index("--status") + 1] if "--status" in argv else None
    feed_jobs = []
    if feed_path:
        try:
            feed_jobs = json.loads(Path(feed_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            feed_jobs = []
    roles, status = collect(feed_jobs=feed_jobs)
    for role in roles:
        print(json.dumps(role, ensure_ascii=False), flush=True)
    if status_path:
        Path(status_path).write_text(json.dumps({"LinkedIn": status}, indent=1), encoding="utf-8")
    log(json.dumps(status))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
