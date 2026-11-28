#!/usr/bin/env python3
"""Live job collector for Meet's role feed (Mumbai MMR, Pune, Gurugram/Noida, Bengaluru).

Reads openings straight from each company's own hiring system, as listed in
ats_config.json next to this file, so titles, posting dates and apply links are
the company's own. Standard library only.

Usage
  python3 collector.py [--days 2] [--company NAME] [--status status.json] [--workers 1] [--previous sources.json]
      Prints one JSON line per opportunity in the configured locations, posted within N days
      or explicitly flagged as undated. Profile relevance is evaluated downstream.
  python3 collector.py check FILE
      FILE holds JSON lines (or a JSON list) of {"id": ..., "applyLink": ...}.
      Confirms each posting is still live on the official system and prints the
      dead ones as JSON lines {"id", "applyLink", "reason"}.

Notes
  - Every request identifies itself honestly and is paced. Some Workday tenants
    answer automated clients with a Cloudflare challenge (HTTP 429); those are
    reported as "blocked" and skipped, never worked around.
  - Output fields: company, target, title, location, city, postedDate, reqId,
    applyLink, descriptionText, source.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from functools import cache

try:
    from .portal_probe import NoRedirect, extract_postings, read_robots
except ImportError:  # Direct script invocation
    from portal_probe import NoRedirect, extract_postings, read_robots

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "ats_config.json")
UA = "job-feed-collector/1.0 (personal job search)"
PAUSE = 1.0  # seconds between requests to the same system

# Retries and pacing. Transient failures (5xx, timeouts) are retried with exponential backoff.
# A rate limit or Cloudflare challenge is waited out a limited number of times, then reported as
# "blocked"; the collector never tries to solve or evade a challenge.
RETRY_STATUSES = {500, 502, 503, 504}
RETRY_BACKOFF = (2.0, 6.0)          # waits before retry 1 and 2 of a transient failure
CHALLENGE_BACKOFF = (20.0, 60.0)    # waits before re-trying after a 429/challenge
MAX_RETRY_AFTER = 120.0             # longest Retry-After we will honour
# Workday tenants share one Cloudflare zone, so their requests are paced as one group rather than per tenant.
RATE_GROUPS = [(re.compile(r"(^|\.)myworkdayjobs\.com$"), "workday", 3.0),
               (re.compile(r"(^|\.)myworkdaysite\.com$"), "workday-site", 1.5)]
DEFAULT_INTERVAL = 0.0
# Total seconds a run may spend waiting out challenges per rate group. Once spent, further challenges in
# that group are reported as blocked immediately instead of stalling the whole run.
CHALLENGE_BUDGET = float(os.getenv("COLLECT_CHALLENGE_BUDGET_SECONDS", "600"))
_rate_lock = threading.Lock()
_rate_next = {}
_challenge_spent = {}

# Cities Meet is open to (updated 24 Nov 2026). CITY_TERMS drive location searches on each system;
# CITY_OF maps a posting's location text to one of the four city labels shown on the feed.
CITY_TERMS = ["Mumbai", "Pune", "Bengaluru", "Bangalore", "Gurugram", "Gurgaon", "Noida", "Remote India"]
CITY_OF = [
    ("Mumbai", re.compile(r"mumbai|bombay|navi mumbai|thane|powai|goregaon|vikhroli|andheri|vashi|airoli|"
                          r"belapur|bkc|bandra kurla|lower parel|worli|malad|turbhe", re.I)),
    ("Pune", re.compile(r"\bpune\b|hinjewadi|kharadi|magarpatta|yerwada|viman nagar|hadapsar", re.I)),
    ("Bengaluru", re.compile(r"bengaluru|bangalore|\bblr\b", re.I)),
    ("Gurugram/Noida", re.compile(r"gurugram|gurgaon|noida|delhi ncr|new delhi|\bdelhi\b", re.I)),
]
LOCATION_OK = re.compile("|".join(r.pattern for _, r in CITY_OF), re.I)
INDIA_REMOTE = re.compile(r"\b(?:remote|anywhere)\b.{0,35}\bindia\b|\bindia\b.{0,35}\bremote\b", re.I)
TITLE_OK = re.compile(r"analy|data scien|decision scien|applied (ai|scien)|machine learning|\bml\b|"
                      r"\bai\b|gen ?ai|\bllm|insight|experiment|causal|forecast|pricing|revenue|growth|"
                      r"marketing science|measurement|attribution|\bcrm\b|personali[sz]|recommend|"
                      r"product analy|strategy|data|statistic|quant|modell?ing|business intelligence|\bbi\b", re.I)
TITLE_BAD = re.compile(r"\bintern\b|internship|trainee|apprentice|director|vice president|\bvp\b|\bsvp\b|"
                       r"\bavp\b|managing director|\bmd\b|\bhead\b|chief|engineer|developer|devops|\bsre\b|"
                       r"architect|administrator|technician|legal|counsel|nurse", re.I)
DATA_ONLY_BAD = re.compile(r"data (entry|center|centre)|database admin", re.I)
SEARCH_TERMS = ["analytics", "data scientist", "data", "insights", "machine learning", "pricing", "analyst", "AI engineer", "data engineer", "generative AI"]


class Blocked(Exception):
    """The system answered with a challenge or rate limit. We stop, never work around it."""


class PortalRestricted(Blocked):
    """A request falls outside the permitted portal paths."""


class CollectionDeadline(Exception):
    """A company or refresh exceeded its configured time budget."""


_company_deadline = ContextVar("company_deadline", default=None)


def remaining():
    deadline = _company_deadline.get()
    if deadline is None:
        return float("inf")
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise CollectionDeadline("collection time budget reached")
    return seconds


def pause(seconds):
    if seconds >= remaining():
        raise CollectionDeadline("collection time budget would be exceeded by the next wait")
    time.sleep(seconds)


class RobotsPolicy(urllib.request.BaseHandler):
    """Check each HTTPS request before it reaches a portal."""

    def __init__(self):
        self.rules = {}
        self.next_request = {}
        self.lock = threading.Lock()

    def https_request(self, request):
        parts = urllib.parse.urlsplit(request.full_url)
        origin = f"https://{parts.netloc}"
        rules = self.rules.get(origin)
        if rules is None:
            try:
                rules = read_robots(origin, timeout=min(15, remaining()))
            except OSError as error:
                raise PortalRestricted(f"robots.txt unavailable for {origin}: {error}") from error
            self.rules[origin] = rules
        if not rules.can_fetch(UA, request.full_url):
            raise PortalRestricted(f"robots.txt excludes {parts.path} on {origin}")
        delay = rules.crawl_delay(UA)
        if delay:
            with self.lock:
                now = time.monotonic()
                wait = max(0, self.next_request.get(origin, now) - now)
                if wait >= remaining():
                    raise CollectionDeadline("crawl delay exceeds the collection time budget")
                self.next_request[origin] = now + wait + delay
            if wait:
                pause(wait)
        return request

    def http_request(self, request):
        raise PortalRestricted("Insecure portal request")


def install_portal_policy():
    urllib.request.install_opener(urllib.request.build_opener(RobotsPolicy(), NoRedirect()))


# ---------------------------------------------------------------- helpers
def rate_group(host):
    host = (host or "").lower().rstrip(".")
    for rx, name, interval in RATE_GROUPS:
        if rx.search(host):
            return name, interval
    return host, DEFAULT_INTERVAL


def throttle(host):
    """Space requests to the same rate group, across worker threads."""
    group, interval = rate_group(host)
    if interval <= 0:
        return
    with _rate_lock:
        now = time.monotonic()
        start = max(now, _rate_next.get(group, 0.0))
        _rate_next[group] = start + interval
    if start > now:
        pause(start - now)


def _spend_challenge_wait(host, wait):
    """Reserve `wait` seconds from the rate group's challenge budget; False when it is used up."""
    group, _ = rate_group(host)
    with _rate_lock:
        spent = _challenge_spent.get(group, 0.0)
        if spent + wait > CHALLENGE_BUDGET:
            return False
        _challenge_spent[group] = spent + wait
        return True


def _retry_after(headers):
    value = (headers or {}).get("Retry-After", "")
    try:
        return max(0.0, min(float(value), MAX_RETRY_AFTER)) if value else None
    except ValueError:
        return None


def http(url, body=None, accept="application/json", headers=None, timeout=40, retry_statuses=(), opener=None):
    """GET (or POST JSON) and return (status, text).

    Retries transient failures with backoff and waits out rate limits a bounded number of times.
    Raises Blocked when a rate limit or challenge persists. `retry_statuses` adds statuses that a
    particular source is known to return transiently (for example an intermittent 403)."""
    h = {"User-Agent": UA, "Accept": accept}
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    host = urllib.parse.urlparse(url).netloc
    open_request = opener.open if opener else urllib.request.urlopen
    transient, challenged = 0, 0
    while True:
        throttle(host)
        req = urllib.request.Request(url, data=data, headers=h)
        try:
            with open_request(req, timeout=min(timeout, remaining())) as r:
                return r.status, r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            with e:
                challenge = e.headers.get("cf-mitigated", "").lower() == "challenge"
                if e.code == 429 or challenge:
                    wait = _retry_after(e.headers) if not challenge else None
                    if challenged < len(CHALLENGE_BACKOFF):
                        wait = wait if wait is not None else CHALLENGE_BACKOFF[challenged]
                    if challenged < len(CHALLENGE_BACKOFF) and _spend_challenge_wait(host, wait):
                        challenged += 1
                        log(f"{host}: HTTP {e.code}{' challenge' if challenge else ''}; waiting {wait:.0f}s "
                            f"(attempt {challenged}/{len(CHALLENGE_BACKOFF)})")
                        pause(wait)
                        continue
                    kind = "challenge" if challenge else "rate limit"
                    raise Blocked(f"HTTP {e.code} ({kind}) from {host} after {challenged} retries") from e
                if (e.code in RETRY_STATUSES or e.code in retry_statuses) and transient < len(RETRY_BACKOFF):
                    pause(RETRY_BACKOFF[transient])
                    transient += 1
                    continue
                return e.code, e.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if transient < len(RETRY_BACKOFF):
                pause(RETRY_BACKOFF[transient])
                transient += 1
                continue
            raise


def get_json(url, body=None, **kw):
    status, text = http(url, body, **kw)
    if status != 200:
        raise RuntimeError(f"HTTP {status} from {url[:120]}")
    return json.loads(text)


def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def to_date(value):
    """Return YYYY-MM-DD from ISO strings, epoch seconds/ms, or 'November 3, 2026'."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        ts = value / 1000 if value > 1e11 else value
        return dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
    s = re.sub(r"\s+", " ", str(value).strip())
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    for fmt in ("%m/%d/%Y", "%B %d, %Y","%b %d, %Y", "%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z", "%d %b %Y", "%d %B %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def closing_from_description(text):
    """Only accept explicit application deadlines; no inferred dates."""
    for line in (text or "").splitlines():
        m = re.search(r"\b(?:application deadline|applications close|closing date|apply by|last date to apply)\s*[:–-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})\b", line, re.I)
        if m:
            parsed = to_date(m.group(1))
            if parsed:
                return parsed
    return None


def jsonld_posting(page):
    """Pull the schema.org JobPosting block out of an HTML page, if present."""
    blocks = re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page)
    return next(iter(extract_postings(blocks)), None)



TECH_ENGINEERING = re.compile(r"\b(?:data|analytics|machine learning|ml|ai|gen\s*ai|generative ai|llm|business intelligence|mlops|etl)\s+(?:\w+\s+){0,2}(?:engineer\w*|developer\w*)\b|\b(?:engineer|developer)\w*\s*[-,:/]\s*(?:data|analytics|machine learning|ml|ai|genai|llm)\b", re.I)
UNRELATED_TITLE = re.compile(r"\b(?:hr|human resources|recruitment|recruiting|talent acquisition|payroll|accounts payable|accounts receivable|customer service|help desk|desktop support|sales representative|legal|compliance officer)\b", re.I)

def title_ok(title):
    title = title or ""
    if UNRELATED_TITLE.search(title) or DATA_ONLY_BAD.search(title):
        return False
    # Only strip engineering exclusions for explicitly data/AI engineering titles.
    check = re.sub(r"\b(?:engineer\w*|developer\w*|devops)\b", "", title, flags=re.I) if TECH_ENGINEERING.search(title) else title
    return bool(title) and not TITLE_BAD.search(check) and bool(TITLE_OK.search(title) or TECH_ENGINEERING.search(title))


def location_ok(loc):
    return bool(LOCATION_OK.search(loc or "") or INDIA_REMOTE.search(loc or ""))


def city_of(loc):
    hits = [name for name, rx in CITY_OF if rx.search(loc or "")]
    return " / ".join(hits) or ("India (remote)" if INDIA_REMOTE.search(loc or "") else "")


def today():
    return dt.date.today().isoformat()


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- adapters
# Each adapter yields "stubs": title, location, reqId, applyLink, postedDate
# (None if only the detail call knows it) and 'detail', a callable returning
# {"postedDate", "descriptionText", "open"} from the official detail source.

# Workday's global reference ID for the country India; the same ID on every tenant. Only the facet's
# parameter name varies (most tenants use "locationCountry", some "Location_Country").
WORKDAY_INDIA = "c4f78be1a8f14da0ab49ce1162348a5e"
WORKDAY_MAX_PAGES = 15


def workday(c):
    """Read a Workday tenant with as few requests as possible.

    With an empty search, Workday lists postings newest first. Filtering to India (country facet) and
    stopping at the first page that reaches past the collection window usually needs one or two requests
    per tenant, instead of one search per city term. Fewer requests means fewer rate-limit challenges;
    challenges are still never solved or evaded. Tenants without a country facet (`"country_facet": null`)
    are read newest first without the facet and filtered by location. Tenants with only a city facet
    (`"location_facet": "locations"`) first read the facet's values (one request, limit 1) and select the
    locations in Meet's cities. `search_terms` keeps the old per-term search for a tenant that needs it."""
    host, tenant, site = c["host"], c["tenant"], c["site"]
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    public = f"https://{host}/en-US/recruiting/{tenant}/{site}" if "myworkdaysite" in host else f"https://{host}/en-US/{site}"
    cutoff = c.get("_cutoff")
    seen = set()
    if c.get("search_terms"):
        queries = [({}, term, 200 // 20) for term in c["search_terms"]]
    elif c.get("location_facet"):
        ids = workday_location_ids(base, c["location_facet"])
        queries = [({c["location_facet"]: ids}, "", WORKDAY_MAX_PAGES)] if ids else []
    else:
        facet = c.get("country_facet", "locationCountry")
        queries = [({facet: [WORKDAY_INDIA]} if facet else {}, "", WORKDAY_MAX_PAGES)]
    for facets, term, max_pages in queries:
        query_paths = set()
        expected_total = None
        for page in range(max_pages):
            body = {"appliedFacets": facets, "limit": 20, "offset": page * 20, "searchText": term}
            status, text = http(f"{base}/jobs", body)
            if status == 400 and page == 0 and not term and "country_facet" not in c and not c.get("location_facet"):
                # This tenant names its country facet differently (or has none): try the other known
                # name, then the city facet. Set "country_facet" or "location_facet" in the config to
                # skip this probing.
                for alt in ("Location_Country", None):
                    pause(PAUSE)
                    if alt:
                        body["appliedFacets"] = facets = {alt: [WORKDAY_INDIA]}
                    else:
                        ids = workday_location_ids(base, "locations")
                        if not ids:
                            break
                        body["appliedFacets"] = facets = {"locations": ids}
                    status, text = http(f"{base}/jobs", body)
                    if status != 400:
                        break
            if status != 200:
                raise RuntimeError(f"HTTP {status} from {base}/jobs")
            d = json.loads(text)
            posts = d["jobPostings"]
            reported_total = d["total"]
            if not isinstance(reported_total, int) or reported_total < 0:
                raise ValueError("Workday response has no valid total")
            # Workday can return total=0 on every page after the first, even
            # while returning full pages. Preserve the query's advertised total.
            expected_total = max(expected_total or 0, reported_total)
            total = expected_total
            paths = {p["externalPath"] for p in posts if p.get("externalPath")}
            if page * 20 < total and not paths.difference(query_paths):
                raise RuntimeError(f"Workday pagination stalled at offset {page * 20} of {total}")
            query_paths.update(paths)
            hints = []
            for p in posts:
                path = p.get("externalPath", "")
                hint = workday_posted_hint(p.get("postedOn"))
                hints.append(hint)
                if not path or path in seen:
                    continue
                seen.add(path)
                yield {"title": p.get("title", ""), "location": p.get("locationsText", ""),
                       "reqId": (p.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0],
                       "applyLink": public + path, "postedDate": None, "postedHint": hint,
                       "detail": lambda path=path: workday_detail(base, path)}
            if page * 20 + len(posts) >= total:
                if len(query_paths) != total:
                    raise ValueError(f"Workday count mismatch: {len(query_paths)} of {total}")
                break
            if len(posts) < body["limit"]:
                raise ValueError(f"Workday short page at offset {body['offset']}: {len(posts)} of {body['limit']}")
            # Newest-first listing: once a page ends past the window, later pages are older still.
            if not term and cutoff and hints and hints[-1] and hints[-1] < cutoff:
                break
            pause(PAUSE)
        else:
            raise RuntimeError(f"Workday pagination reached the {max_pages}-page limit")
        pause(PAUSE)


def workday_location_ids(base, parameter):
    """IDs of a tenant's location-facet values that fall in Meet's cities (or remote India)."""
    d = get_json(f"{base}/jobs", {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
    ids, stack = [], list(d.get("facets") or [])
    while stack:
        f = stack.pop()
        for v in f.get("values") or []:
            if isinstance(v.get("values"), list):
                stack.append(v)
            elif f.get("facetParameter") == parameter and location_ok(v.get("descriptor", "")) and v.get("id"):
                ids.append(v["id"])
    pause(PAUSE)
    return ids


def workday_posted_hint(text):
    """Latest possible posting date implied by Workday's 'Posted N Days Ago' label (None if unknown).

    Used only to skip detail requests for postings that are certainly older than the window; the
    feed's postedDate always comes from the official detail record."""
    s = (text or "").lower()
    if "today" in s:
        return today()
    if "yesterday" in s:
        days = 1
    else:
        m = re.search(r"(\d+)\s*\+?\s*days?", s)
        if not m:
            return None
        days = int(m.group(1)) + (1 if "+" in s else 0)
    return (dt.date.today() - dt.timedelta(days=days)).isoformat()


def workday_detail(base, path):
    status, text = http(f"{base}{path}")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}",
                "descriptionText": "", "postedDate": None}
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    info = json.loads(text).get("jobPostingInfo", {})
    loc = " | ".join(str(v) for v in [info.get("location", "")] + (info.get("additionalLocations") or []) if v)
    closing = to_date(info.get("endDate"))
    ended = bool(closing and closing < today())
    return {"postedDate": to_date(info.get("startDate")), "descriptionText": strip_html(info.get("jobDescription")),
            "open": bool(info) and info.get("canApply", True) and not ended, "location": loc, "closingDate": closing}


def oracle(c):
    host, site = c["host"], c["site"]
    api = f"https://{host}/hcmRestApi/resources/latest"

    @cache
    def detail(rid):
        # The same requisition can appear under several city facets.
        return oracle_detail(api, site, rid)

    # Find location facet ids for the four cities, then list each one newest first.
    loc_ids = []
    for term in c.get("search_terms", CITY_TERMS):
        # Finder values are part of the query string: encode spaces and separators ("Remote India").
        keyword = urllib.parse.quote(term, safe="")
        facets = get_json(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=locationsFacet"
                          f"&finder=findReqs;siteNumber={urllib.parse.quote(site, safe='')},keyword={keyword},"
                          f"facetsList=LOCATIONS,limit=1")
        loc_ids += [f["Id"] for f in facets["items"][0].get("locationsFacet", [])
                    if location_ok(f.get("Name", "")) and f["Id"] not in loc_ids]
        pause(PAUSE)
    for loc_id in loc_ids:
        offset = 0
        while True:
            d = get_json(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                         f"&finder=findReqs;siteNumber={urllib.parse.quote(site, safe='')},"
                         f"locationId={urllib.parse.quote(str(loc_id), safe='')},sortBy=POSTING_DATES_DESC,"
                         f"limit=100,offset={offset}")
            item = d["items"][0]
            reqs = item.get("requisitionList", [])
            for r in reqs:
                rid = r.get("Id")
                yield {"title": r.get("Title", ""), "location": r.get("PrimaryLocation", ""), "reqId": rid,
                       "applyLink": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}",
                       "postedDate": to_date(r.get("PostedDate")),
                       "detail": lambda rid=rid: detail(rid)}
            offset += len(reqs)
            if not reqs or offset >= item.get("TotalJobsCount", 0):
                break
            pause(PAUSE)


def oracle_detail(api, site, rid):
    d = get_json(f'{api}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true'
                 f'&finder=ById;Id={urllib.parse.quote(chr(34) + str(rid) + chr(34), safe="")},'
                 f'siteNumber={urllib.parse.quote(site, safe="")}')
    items = d.get("items", [])
    if not items:
        return {"open": False, "descriptionText": "", "postedDate": None}
    it = items[0]
    text = "\n".join(strip_html(it.get(k)) for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                                                    "ExternalQualificationsStr") if it.get(k))
    end = to_date(it.get("ExternalPostedEndDate"))
    return {"postedDate": to_date(it.get("ExternalPostedStartDate")), "descriptionText": text,
            "open": not (end and end < today()), "closingDate": end}


def eightfold(c):
    host, domain = c["host"], c["domain"]
    seen = set()
    for city, term in [(ci, t) for ci in CITY_TERMS
                       for t in c.get("search_terms", SEARCH_TERMS)]:
        start = 0
        while start < 100:
            d = get_json(f"https://{host}/api/pcsx/search?domain={domain}&query={urllib.parse.quote(term)}"
                         f"&location={urllib.parse.quote(city)}&start={start}&sort_by=timestamp")
            positions = d.get("data", {}).get("positions", [])
            for p in positions:
                pid = p["id"]
                if pid in seen:
                    continue
                seen.add(pid)
                yield {"title": p.get("name", ""), "location": " | ".join(p.get("locations", [])),
                       "reqId": p.get("displayJobId") or pid, "postedDate": to_date(p.get("postedTs")),
                       "applyLink": f"https://{host}/careers/job/{pid}",
                       "detail": lambda pid=pid: eightfold_detail(host, domain, pid)}
            start += 10
            if len(positions) < 10:
                break
            pause(PAUSE)
        pause(PAUSE)


def eightfold_detail(host, domain, pid):
    status, text = http(f"https://{host}/api/pcsx/position_details?position_id={pid}&domain={domain}&hl=en")
    if status not in (200, 404, 410):
        raise RuntimeError(f"HTTP {status}")
    d = json.loads(text).get("data") if status == 200 else None
    if not d:
        return {"open": False, "descriptionText": "", "postedDate": None}
    return {"postedDate": to_date(d.get("postedTs")), "descriptionText": strip_html(d.get("jobDescription")),
            "open": True}


def smartrecruiters(c):
    slug = c["slug"]
    offset = 0
    seen = set()
    while True:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=in&limit=100&offset={offset}")
        page = d["content"]
        total = d["totalFound"]
        if not page and offset < total:
            raise RuntimeError(f"pagination ended at {offset} of {total} postings")
        for p in page:
            loc = p.get("location") or {}
            pid = p["id"]
            if pid in seen:
                raise RuntimeError(f"pagination repeated posting {pid}")
            seen.add(pid)
            yield {"title": p.get("name", ""),
                   "location": ("Remote India" if loc.get("remote") is True and str(loc.get("country", "")).lower() in {"in", "india"} else loc.get("fullLocation") or f"{loc.get('city', '')}, {loc.get('region', '')}"),
                   "reqId": p.get("refNumber") or pid, "postedDate": to_date(p.get("releasedDate")),
                   "applyLink": f"https://jobs.smartrecruiters.com/{slug}/{pid}",
                   "detail": lambda pid=pid: smartrecruiters_detail(slug, pid)}
        offset += len(page)
        if offset >= total:
            break
        pause(PAUSE)


def smartrecruiters_detail(slug, pid):
    status, text = http(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}",
                "descriptionText": "", "postedDate": None}
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    d = json.loads(text)
    secs = (d.get("jobAd") or {}).get("sections", {})
    body = "\n".join(strip_html(s.get("text")) for s in secs.values() if isinstance(s, dict))
    return {"postedDate": to_date(d.get("releasedDate")), "descriptionText": body, "open": d.get("active", True)}


def lever(c):
    slug = c["slug"]
    api = c.get("api_host", "api.lever.co")  # api.eu.lever.co for EU-hosted boards
    for p in get_json(f"https://{api}/v0/postings/{urllib.parse.quote(slug)}?mode=json"):
        cats = p.get("categories", {})
        loc = " | ".join([cats.get("location", "")] + (cats.get("allLocations") or []))
        if str(p.get("workplaceType", "")).lower() == "remote" and re.search(r"\bindia\b", loc, re.I):
            loc = "Remote India | " + loc
        text = p.get("descriptionPlain", "") + "\n" + "\n".join(
            f"{l.get('text', '')}\n{strip_html(l.get('content', ''))}" for l in p.get("lists", []))
        posted = to_date(p.get("createdAt"))
        yield {"title": p.get("text", ""), "location": loc, "reqId": p["id"], "postedDate": posted,
               "applyLink": p.get("hostedUrl"),
               "detail": lambda text=text, posted=posted: {"postedDate": posted, "descriptionText": text, "open": True}}


def greenhouse(c):
    slug = c["slug"]
    for p in get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true").get("jobs", []):
        text = strip_html(html.unescape(p.get("content", "")))
        posted = to_date(p.get("first_published") or p.get("updated_at"))
        yield {"title": p.get("title", ""), "location": (p.get("location") or {}).get("name", ""), "reqId": p["id"],
               "postedDate": posted, "applyLink": p.get("absolute_url"),
               "detail": lambda text=text, posted=posted: {"postedDate": posted, "descriptionText": text, "open": True}}


def amazon(c):
    seen = set()
    places = [("Mumbai", "Maharashtra"), ("Pune", "Maharashtra"), ("Bengaluru", "Karnataka"),
              ("Gurugram", "Haryana"), ("Noida", "Uttar Pradesh")]
    for (city, state), term in [(p, t) for p in places for t in c.get("search_terms", SEARCH_TERMS)]:
        d = get_json("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode(
            {"base_query": term, "loc_query": f"{city}, {state}, IND", "city": city, "country": "IND",
             "result_limit": 100, "sort": "recent"}))
        for j in d.get("jobs", []):
            if j["id_icims"] in seen:
                continue
            seen.add(j["id_icims"])
            text = "\n".join(strip_html(j.get(k)) for k in ("description", "basic_qualifications", "preferred_qualifications"))
            posted = to_date(j.get("posted_date"))
            yield {"title": j.get("title", ""), "location": j.get("normalized_location") or j.get("location", ""),
                   "reqId": j["id_icims"], "postedDate": posted,
                   "applyLink": "https://www.amazon.jobs" + j.get("job_path", ""),
                   "detail": lambda text=text, posted=posted: {"postedDate": posted, "descriptionText": text, "open": True}}
        pause(PAUSE)


def sf_rss(c):
    """SAP SuccessFactors career sites publish an official RSS feed per search (max 20 items each)."""
    host, locale = c["host"], c.get("locale", "en_GB")
    seen = set()
    default_terms = [f"{city} {w}" for city in CITY_TERMS for w in ("analytics", "data", "analyst", "insights")]
    for term in c.get("search_terms", default_terms):
        q = urllib.parse.quote(f"({term})")
        status, text = http(f"https://{host}/services/rss/job/?locale={locale}&keywords={q}",
                            accept="application/rss+xml, application/xml, text/xml")
        if status != 200:
            raise RuntimeError(f"RSS HTTP {status}")
        for item in re.findall(r"(?s)<item>(.*?)</item>", text):
            def tag(name, item=item):
                m = re.search(rf"(?s)<{name}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{name}>", item)
                return m.group(1).strip() if m else ""
            link = html.unescape(tag("link")).split("?")[0]
            if link in seen:
                continue
            seen.add(link)
            raw_title = html.unescape(tag("title"))
            m = re.match(r"(.*)\(([^()]*)\)\s*$", raw_title)
            title, loc = (m.group(1).strip(), m.group(2)) if m else (raw_title, "")
            desc = strip_html(tag("description"))
            rid = re.search(r"Job (?:Number|ID)\W*#?\s*(\d+)", desc) or re.search(r"/(\d+)(?:-[a-z]{2}_[A-Z]{2})?/?$", link)
            posted = to_date(tag("pubDate"))
            yield {"title": title, "location": loc, "reqId": rid.group(1) if rid else link,
                   "postedDate": posted, "applyLink": link,
                   "detail": (lambda link=link: jsonld_detail(link)) if c.get("detail_location") else (lambda desc=desc, posted=posted: {"postedDate": posted, "descriptionText": desc, "open": True})}
        pause(PAUSE)


RADANCY_LINK = re.compile(r'<a\b[^>]*\bhref="(/(?:[a-z]{2}(?:-[a-z]{2})?/)?job/[^"#?]+)"[^>]*>', re.I)


def radancy_results(fragment):
    """Parse a Radancy/TalentBrew results fragment into (link, title, location) tuples.

    Sites differ in markup (h2/h3/strong titles, span/div locations), so each job is the text between
    one job link and the next."""
    out, seen = [], set()
    matches = list(RADANCY_LINK.finditer(fragment))
    for i, m in enumerate(matches):
        link = m.group(1)
        if link in seen:
            continue
        seen.add(link)
        block = fragment[m.start(): matches[i + 1].start() if i + 1 < len(matches) else len(fragment)]
        title = (re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", block, re.S) or re.search(r"<strong[^>]*>(.*?)</strong>", block, re.S)
                 or re.search(r'data-title="([^"]+)"', block))
        loc = re.search(r'class="[^"]*job-location[^"]*"[^>]*>(.*?)</(?:span|div|p)>', block, re.S)
        out.append((link, strip_html(title.group(1)) if title else "", strip_html(loc.group(1)) if loc else ""))
    return out


def radancy(c):
    """Radancy/TalentBrew career sites: the search page's own results endpoint, then JSON-LD on each job page."""
    host = c["host"]
    prefix = c.get("path_prefix", "/en")  # some sites serve search at the root ("")
    seen = set()
    for term in c.get("search_terms", CITY_TERMS):
        url = (f"https://{host}{prefix}/search-jobs/results?ActiveFacetID=0&CurrentPage=1&RecordsPerPage=100"
               f"&Keywords={urllib.parse.quote(term)}"
               "&Location=&SearchResultsModuleName=Search+Results&SearchFiltersModuleName=Search+Filters"
               "&SortCriteria=0&SortDirection=0&SearchType=5")
        d = get_json(url, headers={"X-Requested-With": "XMLHttpRequest"})
        for link, title, loc in radancy_results(d.get("results", "")):
            if link in seen:
                continue
            seen.add(link)
            full = f"https://{host}{link}"
            yield {"title": title, "location": loc, "reqId": link.rstrip("/").rsplit("/", 1)[-1],
                   "postedDate": None, "applyLink": full, "detail": lambda full=full: jsonld_detail(full)}
        pause(PAUSE)


def phenom(c):
    """Phenom People career sites: the site's own search widget service, filtered to India.

    Many companies front their Workday tenant with a Phenom site. The site's search service is a
    different official channel from Workday's API, so it is not affected by Workday's Cloudflare zone."""
    host, locale = c["host"], c.get("locale", "global/en")
    country, lang = locale.split("/")
    page_id = c.get("page_id")
    if not page_id:
        status, page = http(f"https://{host}/{locale}/search-results", accept="text/html")
        if status != 200:
            raise RuntimeError(f"HTTP {status} from search page")
        m = re.search(r'"pageId"\s*:\s*"([^"]+)"', page)
        page_id = m.group(1) if m else "page1"
    seen, offset, size = set(), 0, 50
    seen_pages = set()
    while offset < 10000:
        body = {"lang": f"{lang}_{country}", "deviceType": "desktop", "country": country, "pageName": "search-results",
                "ddoKey": "refineSearch", "sortBy": "Most recent", "subsearch": "", "from": offset, "jobs": True,
                "counts": True, "all_fields": ["country", "city"], "size": size, "clearAll": False,
                "jdsource": "facets", "isSliderEnable": False, "pageId": page_id, "siteType": "external",
                "keywords": "", "global": True, "selected_fields": {"country": [c.get("country_facet", "India")]},
                "locationData": {}}
        d = get_json(f"https://{host}/widgets", body).get("refineSearch", {})
        if d.get("status") not in (200, None):
            raise RuntimeError(f"search service status {d.get('status')}")
        data = d.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise ValueError("Phenom response has no jobs array")
        jobs = data["jobs"]
        total = d.get("totalHits", data.get("totalHits"))
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise ValueError("Phenom response has no valid totalHits")
        before = len(seen)
        signature = json.dumps(jobs, sort_keys=True)
        if jobs and signature in seen_pages:
            raise ValueError(f"Phenom pagination repeated a page at offset {offset}")
        seen_pages.add(signature)
        for j in jobs:
            jid = str(j.get("jobId") or j.get("jobSeqNo") or "")
            if not jid:
                raise ValueError("Phenom listing has no requisition identifier")
            if jid in seen:
                continue
            seen.add(jid)
            loc = " | ".join(filter(None, [j.get("location"), j.get("cityStateCountry"), j.get("city"),
                                           *[str(x) for x in (j.get("multi_location") or [])]]))
            if j.get("isRemote") is True or str(j.get("workplaceType") or j.get("remote") or "").lower() == "remote":
                loc = "Remote India | " + loc
            full = f"https://{host}/{locale}/job/{urllib.parse.quote(jid)}"
            yield {"title": j.get("title", ""), "location": loc, "reqId": jid, "postedDate": to_date(j.get("postedDate")),
                   "applyLink": full, "detail": lambda full=full: phenom_detail(full)}
        offset += len(jobs)
        if len(seen) == before and offset < total:
            raise ValueError(f"Phenom pagination stalled at {offset} of {total}")
        if offset >= total:
            # The portal total includes location-specific copies of requisitions.
            if offset != total:
                raise ValueError(f"Phenom count mismatch: {offset} rows of {total}")
            break
        pause(PAUSE)
    else:
        raise ValueError("Phenom pagination reached the 10000-row limit")


def phenom_detail(url):
    status, page = http(url, accept="text/html")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}",
                "descriptionText": "", "postedDate": None}
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    m = re.search(r"phApp\.ddo\s*=\s*(\{.*?\});\s*phApp", page, re.S)
    job = {}
    if m:
        try:
            job = json.loads(m.group(1)).get("jobDetail", {}).get("data", {}).get("job", {}) or {}
        except ValueError:
            job = {}
    if not job:
        if "ld+json" in page:
            return jsonld_detail(url)
        raise ValueError("Phenom job detail contains no supported structure")
    text = strip_html(job.get("description") or "")
    for key in ("qualifications", "responsibilities"):
        if job.get(key):
            text += "\n" + strip_html(job[key])
    loc = " | ".join(filter(None, [job.get("location"), job.get("cityStateCountry"),
                                   *[str(x) for x in (job.get("multi_location") or [])]]))
    return {"postedDate": to_date(job.get("postedDate")), "descriptionText": text, "location": loc,
            "open": str(job.get("status") or "open").lower() not in {"closed", "inactive", "expired"}}


def avature(c):
    """Avature career sites: the public search results pages, then JSON-LD on each job page."""
    host, path = c["host"], c.get("path", "en_GB/careers")
    seen = set()
    for term in c.get("search_terms", CITY_TERMS):
        offset = 0
        while offset < 300:
            status, page = http(f"https://{host}/{path}/SearchJobs/{urllib.parse.quote(term)}"
                                f"?jobRecordsPerPage=10&jobOffset={offset}", accept="text/html")
            if status != 200:
                raise RuntimeError(f"HTTP {status} from search page")
            articles = re.findall(r'(?s)<article\b[^>]*article--result.*?</article>', page)
            new = 0
            for art in articles:
                m = re.search(r'href="(https://[^"]+/JobDetail/[^"]+)"[^>]*>(.*?)</a>', art, re.S)
                if not m:
                    continue
                link = html.unescape(m.group(1))
                if link in seen:
                    continue
                seen.add(link)
                new += 1
                sub = re.search(r'class="[^"]*article__header__text__subtitle[^"]*"[^>]*>(.*?)</div>', art, re.S)
                yield {"title": strip_html(m.group(2)), "location": strip_html(sub.group(1)) if sub else "",
                       "reqId": link.rstrip("/").rsplit("/", 1)[-1], "postedDate": None, "applyLink": link,
                       "detail": lambda link=link: jsonld_detail(link)}
            if not articles or not new:
                break
            offset += len(articles)
            pause(PAUSE)
        pause(PAUSE)


def jibe(c):
    """Jibe (iCIMS) career sites: the site's own /api/jobs search service, newest first.

    The listing already carries the full description, posting date and location, so no detail request is
    needed. Jibe sites ask for a 5-second crawl delay in robots.txt; pages are spaced accordingly."""
    host, cutoff = c["host"], c.get("_cutoff")
    for page in range(1, 11):
        query = urllib.parse.urlencode({"location": c.get("location", "India"), "page": page, "limit": 100,
                                        "sortBy": "posted_date", "descending": "true"})
        d = get_json(f"https://{host}/api/jobs?{query}")
        jobs = [j.get("data") or {} for j in d.get("jobs") or []]
        for j in jobs:
            slug = str(j.get("slug") or j.get("req_id") or "")
            if not slug:
                continue
            loc = j.get("full_location") or ", ".join(filter(None, [j.get("city"), j.get("state"), j.get("country")]))
            text = "\n".join(strip_html(j.get(k) or "") for k in ("description", "responsibilities", "qualifications")
                             if j.get(k))
            det = {"postedDate": to_date(j.get("posted_date")), "descriptionText": text, "location": loc,
                   "open": str(j.get("searchable", "True")).lower() != "false"}
            yield {"title": j.get("title", ""), "location": loc, "reqId": j.get("req_id") or slug,
                   "postedDate": det["postedDate"], "applyLink": f"https://{host}/jobs/{urllib.parse.quote(slug)}",
                   "detail": lambda det=det: det}
        dates = [to_date(j.get("posted_date")) for j in jobs]
        if not jobs or page * 100 >= (d.get("totalCount") or 0) or (cutoff and dates[-1] and dates[-1] < cutoff):
            break
        pause(max(PAUSE, 5.0))


def paradox(c):
    """Paradox career sites (careers.fedex.com) embed the search result state in the page."""
    host = c["host"]
    seen = set()
    for term in c.get("search_terms", CITY_TERMS):
        status, page = http(f"https://{host}/jobs?keyword={urllib.parse.quote(term)}", accept="text/html")
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        marker = "window.__PRELOAD_STATE__ = "
        state, _ = json.JSONDecoder().raw_decode(page[page.index(marker) + len(marker):])
        for j in state["jobSearch"]["jobs"]:
            if j["uniqueID"] in seen:
                continue
            seen.add(j["uniqueID"])
            loc = " | ".join(f"{l.get('city', '')}, {l.get('state', '')}, {l.get('country', '')}"
                             for l in j.get("locations", []))
            full = f"https://{host}/{j['originalURL']}"
            yield {"title": j.get("title", ""), "location": loc, "reqId": j.get("requisitionID") or j["uniqueID"],
                   "postedDate": None, "applyLink": full, "detail": lambda full=full: jsonld_detail(full)}
        pause(PAUSE)


def icims(c):
    """iCIMS career portals: the official search listing (iframe view), then JSON-LD on each job page."""
    host = c["host"]
    seen = set()
    for page_no, term in [(n, t) for t in c.get("search_terms", CITY_TERMS) for n in range(10)]:
        if page_no == 0:
            new_any = True
        elif not new_any:
            continue
        status, page = http(f"https://{host}/jobs/search?ss=1&searchKeyword={urllib.parse.quote(term)}"
                            f"&in_iframe=1&pr={page_no}", accept="text/html")
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        new = 0
        for block in re.split(r'<div class="row">', page):
            m = re.search(rf'href="(https://{re.escape(host)}/jobs/(\d+)/[^"?]+/job)', block)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            new += 1
            title = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
            loc = re.search(r"Job Locations</span>.*?<dd[^>]*>(.*?)</dd>", block, re.S)
            link = m.group(1)
            yield {"title": strip_html(title.group(1)) if title else "", "location": strip_html(loc.group(1)) if loc else "",
                   "reqId": m.group(2), "postedDate": None, "applyLink": link,
                   "detail": lambda link=link: jsonld_detail(link + "?in_iframe=1")}
        new_any = bool(new)
        pause(PAUSE)


def bofa(c):
    """careers.bankofamerica.com: the job search page's own JSON service, filtered by location later.

    The service only serves offsets inside the first `rows` results (start=100&rows=100 is empty), so
    paging cannot reach later jobs. One request asks for every job; a short answer is reported, not hidden."""
    host = c["host"]
    rows = int(c.get("rows", 3000))
    d = get_json(f"https://{host}/services/jobssearchservlet?start=0&rows={rows}&search=getAllJobs",
                 accept="application/json, text/html", retry_statuses={403})
    jobs = d.get("jobsList") or []
    for j in jobs:
        loc = f"{j.get('city', '')}, {j.get('country', '')} | {j.get('additionalLocations') or ''}"
        full = f"https://{host}{j['jcrURL']}"
        yield {"title": j.get("postingTitle", ""), "location": loc, "reqId": j.get("jobRequisitionId"),
               "postedDate": to_date(j.get("postedDate")), "applyLink": full,
               "detail": lambda full=full: jsonld_detail(full)}
    total = d.get("totalMatches") or 0
    if total > len(jobs):
        raise RuntimeError(f"search service returned {len(jobs)} of {total} jobs; raise 'rows'")


def bnp_paribas(c):
    """Read the official India results, following the board's next-page links."""
    yield from html_job_board(
        c, cards=r'<article class="[^"]*\bcard-offer\b[^"]*">(.*?)</article>',
        link=r'<a href="([^"]+)" class="card-link"', title=r'<h3[^>]*>(.*?)</h3>',
        location=r'<div class="offer-location">(.*?)</div>', detail_path=r'/en/careers/job-offer/[^/]+',
        next_page=r'<a href="([^"]+)"[^>]*aria-label="Go to the next page"',
        detail=lambda url: jsonld_detail(url, bnp_application=True),
        remaining_count=r"See more job offers \(([0-9,]+) left\)",
    )


def natwest(c):
    yield from html_job_board(
        c, cards=r'(<a class="job" [^>]*data-job-card="true"[^>]*>.*?</a>)',
        link=r'href="([^"]+)"', title=r'<p class="job__title">(.*?)</p>',
        location=r'<p class="job__location">(.*?)</p>', detail_path=r'/jobs/\d+-[^/]+',
        next_page=r'<link rel="next" href="([^"]+)"', detail=jsonld_detail,
        requisition=r'<p class="job__reference">(.*?)</p>',
    )


def html_job_board(c, *, cards, link, title, location, detail_path, next_page, detail, remaining_count=None, requisition=None):
    start = c["career_url"]
    origin = urllib.parse.urlsplit(start)
    url = start
    seen_pages = set()
    seen_jobs = set()
    expected_total = None
    while url:
        if url in seen_pages or len(seen_pages) >= 100:
            raise ValueError("Listing pagination loop or page limit")
        seen_pages.add(url)
        status, page = http(url, accept="text/html")
        if status != 200:
            raise RuntimeError(f"Listing HTTP {status}")
        job_cards = re.findall(cards, page, re.S)
        if not job_cards:
            raise ValueError("Listing contains no recognized job cards")
        if len(seen_pages) == 1 and remaining_count:
            count = re.search(remaining_count, page)
            if count:
                expected_total = len(job_cards) + int(count[1].replace(",", ""))
        new_jobs = 0
        for card in job_cards:
            href = re.search(link, card, re.S)
            job_title = re.search(title, card, re.S)
            job_location = re.search(location, card, re.S)
            if not (href and job_title and job_location):
                raise ValueError("Job card schema changed")
            detail_url = urllib.parse.urljoin(start, html.unescape(href[1]))
            parts = urllib.parse.urlsplit(detail_url)
            if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc) or not re.fullmatch(detail_path, parts.path):
                raise ValueError("Unexpected job detail URL")
            reference = re.search(requisition, card, re.S) if requisition else None
            if requisition and not reference:
                raise ValueError("Job card has no requisition identifier")
            job_id = strip_html(reference[1]) if reference else parts.path.rsplit("/", 1)[-1]
            if job_id in seen_jobs:
                continue
            seen_jobs.add(job_id)
            new_jobs += 1
            yield {"title": strip_html(job_title[1]), "location": strip_html(job_location[1]),
                   "reqId": job_id, "postedDate": None, "applyLink": detail_url,
                   "detail": lambda detail_url=detail_url: detail(detail_url)}
        if not new_jobs:
            raise ValueError("Listing pagination returned no new listings")
        next_links = re.findall(next_page, page)
        url = urllib.parse.urljoin(start, html.unescape(next_links[0])) if next_links else None
        if url:
            parts = urllib.parse.urlsplit(url)
            if (parts.scheme, parts.netloc, parts.path) != (origin.scheme, origin.netloc, origin.path):
                raise ValueError("Unexpected next-page URL")
            pause(PAUSE)
    if expected_total is not None and len(seen_jobs) != expected_total:
        raise ValueError(f"Listing count mismatch: {len(seen_jobs)} of {expected_total} advertised jobs")


def jsonld_detail(url, *, bnp_application=False):
    status, page = http(url, accept="text/html")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}",
                "descriptionText": "", "postedDate": None}
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    jp = jsonld_posting(page)
    if jp is None:
        raise ValueError("job detail page has no JobPosting structured data")
    expired = to_date(jp.get("validThrough"))
    locations = jp.get("jobLocation") or []
    locations = locations if isinstance(locations, list) else [locations]
    parts = []
    for loc in locations:
        address = loc.get("address", {}) if isinstance(loc, dict) else {}
        if isinstance(address, dict):
            country = address.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name")
            fields = [address.get("addressLocality"), address.get("addressRegion"), country]
            parts.append(", ".join(value for value in fields if isinstance(value, str) and value))
    requirements = jp.get("applicantLocationRequirements") or []
    if not isinstance(requirements, list):
        requirements = [requirements]
    if str(jp.get("jobLocationType", "")).upper() == "TELECOMMUTE" and any(
        isinstance(requirement, dict) and str(requirement.get("name", "")).strip().casefold() in {"india", "in"}
        for requirement in requirements
    ):
        parts.append("Remote India")
    application_url = None
    if bnp_application:
        for href in re.findall(r'href="([^"]+)"', page):
            candidate = html.unescape(href)
            link = urllib.parse.urlsplit(candidate)
            if (link.scheme == "https" and link.netloc == "bwelcome.hr.bnpparibas"
                    and link.path == "/en_US/externalcareers/JobDetails"
                    and urllib.parse.parse_qs(link.query).get("jobId")):
                application_url = candidate
                break
        if application_url is None:
            raise ValueError("BNP Paribas detail has no official application link")
    identifier = jp.get("identifier")
    requisition = identifier.get("value") if isinstance(identifier, dict) else None
    return {"location": " | ".join(filter(None, parts)), "postedDate": to_date(jp.get("datePosted")),
            "descriptionText": strip_html(jp.get("description", "")), "officialReqId": requisition,
            **({"officialApplicationUrl": application_url} if application_url else {}),
            "open": bool(jp) and not (expired and expired < today()), "closingDate": expired}


def phonepe(c):
    """Read the public snapshot linked by PhonePe's careers page."""
    feed = c["feed_url"]
    detail_host = "jobs.smartrecruiters.com"
    opener = urllib.request.build_opener(RobotsPolicy(), NoRedirect())

    def request(url, accept):
        return http(url, accept=accept, opener=opener)

    def detail(url):
        status, page = request(url, "text/html")
        if status in (404, 410):
            return {"open": False, "closedReason": f"official detail HTTP {status}"}
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        date = re.search(r'<meta itemprop="datePosted" content="([^"]+)"', page)
        sections = re.findall(r'<section class="job-section"[^>]*>(.*?)</section>', page, re.S)
        if not date or not sections:
            raise ValueError("PhonePe job detail has no posting date or description sections")
        return {"postedDate": to_date(date[1]), "descriptionText": strip_html("\n".join(sections))}

    status, payload = request(feed, "application/json")
    if status != 200:
        raise RuntimeError(f"HTTP {status} from PhonePe's job feed")
    snapshot = json.loads(payload)
    rows = snapshot["results"]
    for row in rows:
        if row["status"] != "PUBLIC":
            continue
        url = row["applyUrl"] or ""
        parts = urllib.parse.urlsplit(url)
        match = re.fullmatch(r"/PHONEPELIMITED/(\d+)(?:-[^/]*)?/?", parts.path)
        if parts.scheme != "https" or parts.netloc != detail_host or not match:
            raise ValueError("Public PhonePe listing has an unrecognized application URL")
        yield {"title": row["title"], "location": row["location"], "reqId": match[1],
               "postedDate": None, "applyLink": url, "detail": lambda url=url: detail(url)}
    if len(rows) != snapshot["totalCount"] or len(rows) == 1000:
        raise RuntimeError("PhonePe snapshot length is inconsistent or at the observed 1,000-row limit")


ADAPTERS = {"workday": workday, "oracle": oracle, "eightfold": eightfold, "smartrecruiters": smartrecruiters,
            "lever": lever, "greenhouse": greenhouse, "amazon": amazon, "sf_rss": sf_rss, "radancy": radancy,
            "paradox": paradox, "icims": icims, "bofa": bofa, "phenom": phenom, "avature": avature, "jibe": jibe,
            "phonepe": phonepe, "bnp_paribas": bnp_paribas, "natwest": natwest}

# These adapters use a shared URL regardless of the company slug.
SHARED_HOSTS = {"smartrecruiters": "api.smartrecruiters.com", "lever": "api.lever.co",
                "greenhouse": "boards-api.greenhouse.io", "amazon": "www.amazon.jobs"}

# Source states written to the status file. Only "ok" counts as a successful collection.
#   ok           listings returned and every request succeeded
#   empty        the source answered but returned no listings at all (configuration suspect; not a success)
#   partial      some listings were read before an error or block stopped the source
#   blocked      rate limit / challenge before any listing was read
#   failed       error before any listing was read
#   skipped      not attempted (shared host already blocked, or run time budget reached)
#   unconfigured no machine-readable source configured (type "none")
#   disabled     configured but not activated ("enabled": false), e.g. a screened candidate awaiting approval
STATES = ("ok", "empty", "partial", "blocked", "failed", "skipped", "unconfigured", "disabled")
COMPANY_DEADLINE = float(os.getenv("COLLECT_COMPANY_DEADLINE_SECONDS", "180"))
DEADLINE = float(os.getenv("COLLECT_DEADLINE_SECONDS", "2100"))  # stop starting new companies after this


def source_state(st):
    """Derive a source's state from its counters and error, without trusting `error is None` alone."""
    if st.get("disabled"):
        return "disabled"
    if st["type"] == "none":
        return "unconfigured"
    error = st.get("error")
    if error and error.startswith("skipped"):
        return "skipped"
    if error:
        if st["listed"] > 0 or st["kept"] > 0:
            return "partial"
        return "blocked" if error.startswith("blocked") else "failed"
    if st.get("detail_errors") or st.get("detail_blocked"):
        return "partial"
    return "ok" if st["listed"] > 0 else "empty"


def coverage(statuses):
    """Summarise source states. `configured` counts only sources with an adapter that are enabled."""
    counts = {state: 0 for state in STATES}
    for st in statuses.values():
        counts[st.get("state") or source_state(st)] += 1
    configured = sum(counts[k] for k in ("ok", "empty", "partial", "blocked", "failed", "skipped"))
    # "failed" keeps its dashboard meaning (configured but not fully successful); "failed_only" is the state.
    counts["failed_only"] = counts.pop("failed")
    return {**counts, "total": len(statuses), "configured": configured, "successful": counts["ok"],
            "failed": configured - counts["ok"]}


# ---------------------------------------------------------------- collect
def collect_company(c, cutoff, status, roles):
    detail_blocked = None
    for stub in ADAPTERS[c["type"]]({**c, "_cutoff": cutoff}):
        remaining()
        status["listed"] += 1
        if not location_ok(stub["location"]) and not c.get("detail_location"):
            continue
        status["in_cities"] += 1
        # Collection is deliberately broader than recommendation. The profile matcher
        # needs the responsibilities before it can judge an unfamiliar role title.
        if stub["postedDate"] and stub["postedDate"] < cutoff:
            continue
        if stub.get("postedHint") and stub["postedHint"] < cutoff:
            continue  # the listing already shows the posting is older than the window
        try:
            if detail_blocked:
                raise detail_blocked
            det = stub["detail"]()
        except Blocked as e:
            detail_blocked = e
            status["detail_blocked"] = status.get("detail_blocked", 0) + 1
            det = {"detailPending": True}
        except CollectionDeadline:
            raise
        except Exception as e:  # Preserve the official listing while its detail is pending.
            status["detail_errors"] = status.get("detail_errors", 0) + 1
            log(f"{c['name']}: detail failed for {stub['applyLink']}: {e}")
            det = {"detailPending": True}
        posted = det.get("postedDate") or stub["postedDate"] or stub.get("postedHint")
        closed = det.get("closedReason")
        explicit_end = det.get("closingDate") or stub.get("closingDate")
        if explicit_end and explicit_end < today():
            closed = closed or f"official closing date {explicit_end} passed"
        if closed:
            status.setdefault("closures", []).append({
                "reqId": str(stub["reqId"]), "applyLink": stub["applyLink"], "reason": closed,
            })
            continue
        if not det.get("open", True) or (posted and posted < cutoff):
            continue
        location = det.get("location") or stub["location"]
        if not location_ok(location):
            continue
        closing = det.get("closingDate") or stub.get("closingDate") or closing_from_description(det.get("descriptionText", ""))
        if closing and closing < today():
            continue
        status["kept"] += 1
        roles.append({"company": c["name"], "target": bool(c.get("target")), "title": stub["title"].strip(),
                      "location": location, "city": city_of(location), "postedDate": posted, "closingDate": closing,
                      "reqId": str(stub["reqId"]), "applyLink": stub["applyLink"],
                      **({"officialReqId": str(det["officialReqId"])} if det.get("officialReqId") else {}),
                      **({"officialApplicationUrl": det["officialApplicationUrl"]} if det.get("officialApplicationUrl") else {}),
                      "descriptionText": det.get("descriptionText", ""), "source": c["type"],
                      **({"postingDateUnknown": True} if not posted else {}),
                      **({"detailPending": True} if det.get("detailPending") or not det.get("descriptionText") else {})})
        pause(PAUSE / 2)


def prioritise(companies, previous):
    """Put sources that were not collected last run first, keeping config order otherwise.

    Paced groups (all Workday tenants) share one challenge budget, so the companies late in the group
    are the ones left blocked when it runs out. Starting each run with the companies that missed out
    last time spreads coverage across runs instead of always losing the same ones."""
    if not previous:
        return companies
    done = {"ok", "partial", "empty"}
    return sorted(companies, key=lambda c: (previous.get(c["name"]) or {}).get("state") in done)


def collect(days, only=None, status_path=None, workers=1, deadline=None, previous=None):
    if workers < 1:
        raise ValueError("workers must be at least 1")
    with open(CONFIG, encoding="utf-8") as f:
        companies = prioritise(json.load(f)["companies"], previous)
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    status, roles, hosts = {}, {}, {}
    for c in companies:
        name, kind = c["name"], c.get("type")
        if only and name.lower() != only.lower():
            continue
        status[name] = {"type": kind, "listed": 0, "in_cities": 0, "kept": 0, "error": None}
        if c.get("enabled", True) is False and not only:
            status[name]["disabled"] = True
            status[name]["error"] = c.get("reason") or "configured but not enabled"
        elif kind in ADAPTERS:
            host = (c.get("api_host") or SHARED_HOSTS.get(kind) or c.get("host") or kind).lower().rstrip(".")
            # Hosts in a paced rate group (all Workday tenants) share one lane, so waiting on that group
            # never occupies more than one worker and other career sites keep moving.
            group, interval = rate_group(host)
            hosts.setdefault(group if interval > 0 else host, []).append(c)
            roles[name] = []
        else:
            status[name]["error"] = c.get("reason") or "no machine-readable listing configured"
    started = time.monotonic()
    limit = DEADLINE if deadline is None else deadline

    def host_of(c):
        return (c.get("api_host") or SHARED_HOSTS.get(c["type"]) or c.get("host") or c["type"]).lower().rstrip(".")

    def collect_host(group):
        blocked = {}
        for index, c in enumerate(group):
            name = c["name"]
            st = status[name]
            company_started = time.monotonic()
            if host_of(c) in blocked:
                st["error"] = f"skipped after host was {blocked[host_of(c)]}"
            elif limit and company_started - started > limit:
                st["error"] = f"skipped: run time budget of {limit:.0f}s reached"
            else:
                if index:
                    pause(PAUSE)
                # Large HTML boards need a longer sequential crawl, not faster requests.
                # The global run deadline still bounds any source-specific allowance.
                try:
                    budget = float(c.get("timeout_seconds", COMPANY_DEADLINE))
                except (TypeError, ValueError):
                    budget = 0
                if not 0 < budget <= 3600:
                    st["error"] = "Invalid timeout_seconds: expected 0 < seconds <= 3600"
                    st["state"] = source_state(st)
                    continue
                expires = min(company_started + budget, started + limit if limit else float("inf"))
                deadline_token = _company_deadline.set(expires)
                try:
                    collect_company(c, cutoff, st, roles[name])
                    if st.get("detail_errors"):
                        st["error"] = f"{st['detail_errors']} detail requests failed; partial results"
                    elif st.get("detail_blocked"):
                        st["error"] = (f"{st['detail_blocked']} roles kept from the listing without a description "
                                       "(detail page blocked by a challenge)")
                except PortalRestricted as e:
                    st["error"] = f"blocked: {e}"
                except Blocked as e:
                    # A challenge on one Workday tenant says nothing about the next tenant's site, so only
                    # companies sharing the exact same host are skipped.
                    blocked[host_of(c)] = st["error"] = f"blocked: {e}"
                except Exception as e:
                    st["error"] = f"{type(e).__name__}: {e}"
                finally:
                    _company_deadline.reset(deadline_token)
            st["state"] = source_state(st)
            st["seconds"] = round(time.monotonic() - company_started, 1)
            log(f"{name} ({st['seconds']:.1f}s): {st}")

    log(f"Checking {len(roles)} companies across {len(hosts)} hosts with up to {workers} workers")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(collect_host, hosts.values()))
    for st in status.values():
        st.setdefault("state", source_state(st))
    for company_roles in roles.values():
        for role in company_roles:
            print(json.dumps(role, ensure_ascii=False), flush=True)
    if status_path:
        with open(status_path, "w", encoding="utf-8") as f:
            json.dump(status, f, indent=1)
    log(f"Coverage: {json.dumps(coverage(status))}")
    log(f"Finished checking career sites in {time.monotonic() - started:.1f}s")
    return status


# ---------------------------------------------------------------- check
def check_one(link):
    """Return (alive, reason) for one official apply link. alive is None when we could not tell."""
    u = urllib.parse.urlparse(link)
    host, path = u.netloc, u.path
    try:
        if "myworkdayjobs.com" in host:
            m = re.match(r"/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/.+)", path)
            site, jpath = m.groups()
            det = workday_detail(f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}", jpath)
            return det["open"], "" if det["open"] else "closed on Workday"
        if "myworkdaysite.com" in host:
            m = re.match(r"/(?:[a-z]{2}-[A-Z]{2}/)?recruiting/([^/]+)/([^/]+)(/job/.+)", path)
            tenant, site, jpath = m.groups()
            det = workday_detail(f"https://{host}/wday/cxs/{tenant}/{site}", jpath)
            return det["open"], "" if det["open"] else "closed on Workday"
        if "oraclecloud.com" in host:
            m = re.search(r"/sites/([^/]+)/job/(\d+)", path)
            det = oracle_detail(f"https://{host}/hcmRestApi/resources/latest", m.group(1), m.group(2))
            return det["open"], "" if det["open"] else "requisition not found or ended"
        if "eightfold.ai" in host:
            cfg = {c.get("host"): c for c in json.load(open(CONFIG))["companies"]}
            det = eightfold_detail(host, cfg[host]["domain"], path.rstrip("/").rsplit("/", 1)[-1])
            return det["open"], "" if det["open"] else "position not found"
        if host == "jobs.smartrecruiters.com":
            slug, pid = path.strip("/").split("/")[:2]
            det = smartrecruiters_detail(slug, pid)
            return det["open"], "" if det["open"] else "posting inactive"
        if host == "jobs.lever.co":
            slug, pid = path.strip("/").split("/")[:2]
            status, _ = http(f"https://api.lever.co/v0/postings/{slug}/{pid}")
            return (True if status == 200 else False if status in (404, 410) else None), f"HTTP {status}"
        status, page = http(link, accept="text/html")
        if status in (404, 410):
            return False, f"HTTP {status}"
        if status != 200:
            return None, f"HTTP {status}"
        if re.search(r"no longer (available|accepting)|job (has )?expired|position (has been )?filled|"
                     r"job not found|job you are looking for", page, re.I):
            return False, "page says closed"
        jp = jsonld_posting(page)
        if jp and to_date(jp.get("validThrough")) and to_date(jp["validThrough"]) < today():
            return False, "validThrough passed"
        return True, ""
    except Blocked as e:
        return None, f"blocked: {e}"
    except Exception as e:
        return None, f"check error: {type(e).__name__}: {e}"


def check(path):
    with open(path, encoding="utf-8") as source:
        raw = source.read().strip()
    items = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.split("\n") if line.strip()]
    for it in items:
        alive, reason = check_one(it["applyLink"])
        if alive is False:
            print(json.dumps({"id": it["id"], "applyLink": it["applyLink"], "reason": reason}), flush=True)
        else:
            log(f"{it['id']}: {'live' if alive else 'unknown (' + reason + ')'}")
        pause(PAUSE)


def main(argv):
    install_portal_policy()
    if argv and argv[0] == "check":
        return check(argv[1])
    days = int(argv[argv.index("--days") + 1]) if "--days" in argv else 2
    only = argv[argv.index("--company") + 1] if "--company" in argv else None
    status_path = argv[argv.index("--status") + 1] if "--status" in argv else None
    workers = int(argv[argv.index("--workers") + 1]) if "--workers" in argv else 1
    previous = None
    if "--previous" in argv:
        # Source states from the last published run (meta.json "sources"), used only to order the run.
        try:
            with open(argv[argv.index("--previous") + 1], encoding="utf-8") as f:
                previous = json.load(f)
        except (OSError, ValueError):
            previous = None
    collect(days, only, status_path, workers, previous=previous)
    if "--discovery-cache" in argv and status_path and not only:
        from contextlib import redirect_stdout
        from collector.portal_discovery import main as discover_portals

        cache_path = argv[argv.index("--discovery-cache") + 1]
        try:
            with redirect_stdout(sys.stderr):
                discover_portals(["--health", str(status_path), "--cache", cache_path, "--registry", str(CONFIG)])
        except Exception as error:
            log(f"Portal rediscovery unavailable: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
