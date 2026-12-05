#!/usr/bin/env python3
"""Live job collector for Meet's role feed (Mumbai metro).

Reads openings straight from each company's own hiring system, as listed in
ats_config.json next to this file, so titles, posting dates and apply links are
the company's own.

Usage
  python3 collector.py [--days 2] [--company NAME] [--status status.json] [--workers 1] [--previous sources.json] [--mode full|quick]
                       [--robots-cache robots.json] [--rate-state rate.json] [--detail-cache details.json] [--apify-cache apify.json]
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
import base64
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
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from functools import cache
from http.client import IncompleteRead
from html.parser import HTMLParser
from statistics import median
from xml.etree import ElementTree

try:
    from . import public_boards
    from .locations import clean_location, location_ok
    from .portal_probe import NoRedirect, extract_postings, parse_robots, read_robots, sitemap_links
except ImportError:  # Direct script invocation
    import public_boards
    from locations import clean_location, location_ok
    from portal_probe import NoRedirect, extract_postings, parse_robots, read_robots, sitemap_links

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
MAX_INLINE_RETRY_WAIT = 120.0       # Longer waits are persisted for a later run.
RESTRICTION_COOLDOWN = 3 * 3600
RATE_STATE = {}
# Workday tenants share one Cloudflare zone, so their requests are paced as one group rather than per tenant.
RATE_GROUPS = [(re.compile(r"(^|\.)myworkdayjobs\.com$"), "workday", 3.0),
               (re.compile(r"(^|\.)myworkdaysite\.com$"), "workday-site", 1.5)]
DEFAULT_INTERVAL = 0.0
# Total seconds a run may spend waiting out challenges per rate group. Once spent, further challenges in
# that group are reported as blocked immediately instead of stalling the whole run.
# 300 s still lets about four tenants wait out a challenge each run; the old 600 s default made the Workday lane
# alone take over ten minutes while it mostly bought the same handful of tenants.
CHALLENGE_BUDGET = float(os.getenv("COLLECT_CHALLENGE_BUDGET_SECONDS", "300"))
_rate_lock = threading.Lock()
_rate_next = {}
_challenge_spent = {}
PEOPLESTRONG_API_PATH = "/api/cp/rest/altone/cp"
PEOPLESTRONG_LIST_PATH = PEOPLESTRONG_API_PATH + "/jobs/v1"


def is_peoplestrong_host(host):
    return bool(host and host.endswith(".peoplestrong.com"))

CITY_TERMS = ["Mumbai"]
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


class RobotsPathExcluded(PortalRestricted):
    pass


class CollectionDeadline(Exception):
    """A company or refresh exceeded its configured time budget."""


_company_deadline = ContextVar("company_deadline", default=None)

# Official detail records already in the published feed, keyed like build_feed_json ("company|reqId", lower case).
# A role still on its official listing reuses its stored description instead of downloading the detail page
# again; the refresh job only passes records checked within the last day, so each detail is re-read daily.
KNOWN_DETAILS = {}
DETAIL_REUSE_HOURS = float(os.getenv("FEED_DETAIL_REUSE_HOURS", "24"))
DETAIL_CACHE_BYTES = 16 * 1024 * 1024
KNOWN_DETAIL_FIELDS = ("postedDate", "closingDate", "location", "descriptionText", "officialReqId",
                       "officialApplicationUrl")


def known_detail(company, req_id, source=None, apply_link=None):
    record = KNOWN_DETAILS.get(f"{company}|{req_id}".lower())
    if not record or not record.get("descriptionText"):
        return None
    if record.get("source") and record["source"] != source:
        return None
    if record.get("applyLink") and record["applyLink"] != apply_link:
        return None
    return {"open": True, **{k: record[k] for k in KNOWN_DETAIL_FIELDS if record.get(k)},
            "detailCheckedAt": record.get("detailCheckedAt")}


def detail_is_fresh(record, now, hours=DETAIL_REUSE_HOURS):
    try:
        checked = dt.datetime.fromisoformat(record["detailCheckedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return checked.tzinfo is not None and 0 <= (now - checked).total_seconds() <= hours * 3600


def load_detail_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    now = _utcnow()
    return {key: record for key, record in (data.items() if isinstance(data, dict) else ())
            if isinstance(record, dict) and record.get("applyLink") and record.get("source")
            and record.get("descriptionText") and detail_is_fresh(record, now)}


def save_detail_cache(path):
    now = _utcnow()
    records = ((key, record) for key, record in KNOWN_DETAILS.items()
               if record.get("applyLink") and record.get("source") and detail_is_fresh(record, now))
    with open(path, "wb") as f:
        f.write(b"{")
        for key, record in sorted(records, key=lambda pair: pair[1]["detailCheckedAt"], reverse=True):
            member = (json.dumps(key) + ":" + json.dumps(record)).encode()
            if f.tell() + len(member) + 2 > DETAIL_CACHE_BYTES:
                continue
            if f.tell() > 1:
                f.write(b",")
            f.write(member)
        f.write(b"}")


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


# robots.txt policies carried between runs (RFC 9309, section 2.4). A copy younger than ROBOTS_FRESH_HOURS is
# reused without a request, which spares the 38 Workday tenants (one Cloudflare zone) a robots.txt request each per
# run. An older copy is only used when the live file is unreachable (HTTP 429, 5xx or a network failure), and
# never beyond ROBOTS_STALE_DAYS. A readable refusal (401, 403, 406, HTML, login redirect) always stops collection.
ROBOTS_FRESH_HOURS = float(os.getenv("COLLECT_ROBOTS_FRESH_HOURS", "24"))
ROBOTS_STALE_DAYS = float(os.getenv("COLLECT_ROBOTS_STALE_DAYS", "7"))
ROBOTS_CACHE = {}


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def robots_cache_age(origin, now=None):
    """Seconds since the cached policy for ``origin`` was fetched, or None."""
    entry = ROBOTS_CACHE.get(origin)
    try:
        fetched = dt.datetime.fromisoformat(entry["fetched_at"])
    except (TypeError, KeyError, ValueError):
        return None
    if fetched.tzinfo is None or not isinstance(entry.get("body"), str):
        return None
    return ((now or _utcnow()) - fetched).total_seconds()


def load_robots_cache(path):
    ROBOTS_CACHE.clear()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    for origin, entry in (data.items() if isinstance(data, dict) else ()):
        if isinstance(origin, str) and origin.startswith("https://") and isinstance(entry, dict):
            ROBOTS_CACHE[origin] = entry
            age = robots_cache_age(origin)
            if age is None or age > ROBOTS_STALE_DAYS * 86400:
                del ROBOTS_CACHE[origin]


def save_robots_cache(path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({origin: entry for origin, entry in ROBOTS_CACHE.items()
                   if (age := robots_cache_age(origin)) is not None and age <= ROBOTS_STALE_DAYS * 86400}, f)


def _robots_unreachable(error):
    """True for failures RFC 9309 treats as an unreachable policy, rather than a refusal."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or error.code >= 500
    return isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError, IncompleteRead))


class RobotsPolicy(urllib.request.BaseHandler):
    """Check each HTTPS request before it reaches a portal."""

    def __init__(self):
        self.rules = {}
        self.next_request = {}
        self.lock = threading.Lock()

    def load(self, origin, host):
        age = robots_cache_age(origin)
        if age is not None and 0 <= age <= ROBOTS_FRESH_HOURS * 3600:
            return parse_robots(ROBOTS_CACHE[origin]["body"])
        transient, challenged = 0, 0
        while True:
            # robots.txt counts as a request to the portal: pace it in the host's rate group (Workday tenants
            # share one Cloudflare zone), and space the request it guards from it again below.
            throttle(host)
            policies = []
            try:
                rules = read_robots(origin, timeout=min(15, remaining()), on_policy=policies.append)
            except OSError as error:
                code = getattr(error, "code", None)
                headers = getattr(error, "headers", None) or {}
                challenge = code is not None and headers.get("cf-mitigated", "").lower() == "challenge"
                if code == 429 or challenge:
                    wait = _register_limit(host, headers, challenged, challenge)
                    if not challenge and _can_wait(host, wait, challenged):
                        challenged += 1
                        log(f"{origin}/robots.txt: HTTP {code}; waiting {wait:.0f}s "
                            f"(attempt {challenged}/{len(CHALLENGE_BACKOFF)})")
                        pause(wait)
                        continue
                    if not challenge and _retry_after(headers) is None:
                        _defer_host(host, RESTRICTION_COOLDOWN)
                elif code in (401, 403, 451):
                    _defer_host(host, RESTRICTION_COOLDOWN)
                elif code == 503 and (wait := _retry_after(headers)) is not None:
                    _defer_host(host, wait)
                    if _can_wait(host, wait, transient):
                        pause(wait)
                        transient += 1
                        continue
                elif _robots_unreachable(error) and transient < len(RETRY_BACKOFF):
                    pause(RETRY_BACKOFF[transient])
                    transient += 1
                    continue
                if (_robots_unreachable(error) and code != 429 and not challenge and age is not None
                        and age <= ROBOTS_STALE_DAYS * 86400
                        and not (code == 503 and _retry_after(headers) is not None)):
                    log(f"{origin}/robots.txt unreachable ({error}); using the policy fetched "
                        f"{age / 3600:.1f}h ago")
                    return parse_robots(ROBOTS_CACHE[origin]["body"])
                raise PortalRestricted(f"robots.txt unavailable for {origin}: {error}") from error
            if policies:
                ROBOTS_CACHE[origin] = {"body": policies[-1], "fetched_at": _utcnow().isoformat(timespec="seconds")}
            throttle(host)
            return rules

    def https_request(self, request):
        parts = urllib.parse.urlsplit(request.full_url)
        origin = f"https://{parts.netloc}"
        rules = self.rules.get(origin)
        if rules is None:
            rules = self.rules[origin] = self.load(origin, parts.netloc)
        if not rules.can_fetch(UA, request.full_url):
            raise RobotsPathExcluded(f"robots.txt excludes {parts.path} on {origin}")
        delay = rules.crawl_delay(UA) or 0
        intervals = {origin: delay} if delay else {}
        if is_peoplestrong_host(parts.hostname):
            # Pace from the start of the request so time spent on a response or detail
            # can satisfy the interval before the next page. Robots may require longer.
            intervals[origin] = max(delay, PAUSE / 2)
            if parts.path == PEOPLESTRONG_LIST_PATH:
                intervals[(origin, "listing")] = PAUSE
        if intervals:
            with self.lock:
                now = time.monotonic()
                start = max(now, *(self.next_request.get(key, now) for key in intervals))
                wait = start - now
                if wait >= remaining():
                    raise CollectionDeadline("crawl delay exceeds the collection time budget")
                for key, interval in intervals.items():
                    self.next_request[key] = start + interval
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
    with _rate_lock:
        now_wall = time.time()
        until = RATE_STATE.get(host.lower(), {}).get("until", 0)
        if until > now_wall:
            raise Blocked(f"cooldown for {host} until {dt.datetime.fromtimestamp(until, dt.timezone.utc).isoformat()}")
        pacing = RATE_STATE.get(group, {})
        if pacing.get("pace_until", 0) > now_wall:
            interval = max(interval, pacing["interval"])
        if interval <= 0:
            return
        now = time.monotonic()
        start = max(now, _rate_next.get(group, 0.0))
        wait = start - now
        if wait >= remaining():
            raise CollectionDeadline("request pacing exceeds the collection time budget")
        _rate_next[group] = start + interval
    if wait:
        pause(wait)


def _spend_challenge_wait(host, wait):
    """Reserve `wait` seconds from the rate group's challenge budget; False when it is used up."""
    group, _ = rate_group(host)
    with _rate_lock:
        spent = _challenge_spent.get(group, 0.0)
        if spent + wait > CHALLENGE_BUDGET:
            return False
        _challenge_spent[group] = spent + wait
        return True


def _retry_after(headers, now=None):
    value = (headers or {}).get("Retry-After", "").strip()
    try:
        if re.fullmatch(r"[0-9]+", value):
            return float(int(value))
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=dt.timezone.utc)
        return max(0.0, (date - (now or _utcnow())).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def _defer_host(host, wait):
    with _rate_lock:
        state = RATE_STATE.setdefault(host.lower(), {})
        # A delay beyond datetime's representable range is effectively indefinite.
        until = min(time.time() + wait, 253402300799)
        state["until"] = max(state.get("until", 0), until)


def _register_limit(host, headers, attempt, challenge):
    wait = _retry_after(headers)
    if challenge:
        wait = max(wait or 0, RESTRICTION_COOLDOWN)
    elif wait is None:
        wait = CHALLENGE_BACKOFF[min(attempt, len(CHALLENGE_BACKOFF) - 1)]
        if attempt >= len(CHALLENGE_BACKOFF):
            wait = max(wait, RESTRICTION_COOLDOWN)
    _defer_host(host, wait)
    if not challenge:
        group, base = rate_group(host)
        with _rate_lock:
            state = RATE_STATE.setdefault(group, {})
            now = time.time()
            prior = state.get("interval", 0) if state.get("pace_until", 0) > now else 0
            state.update(interval=min(30, max(1, base, prior) * 2), pace_until=now + RESTRICTION_COOLDOWN)
    return wait


def _can_wait(host, wait, attempt):
    return (attempt < len(CHALLENGE_BACKOFF) and wait <= MAX_INLINE_RETRY_WAIT
            and wait < remaining() and _spend_challenge_wait(host, wait))


def load_rate_state(path):
    RATE_STATE.clear()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return
    if not isinstance(data, dict):
        raise ValueError("Collector rate state must be an object")
    for key, state in data.items():
        if not isinstance(state, dict):
            continue
        numbers = {field: value for field, value in state.items()
                   if field in {"until", "pace_until", "interval"}
                   and type(value) in (float, int) and 0 <= value <= 253402300799}
        if numbers.get("until", 0) > time.time():
            RATE_STATE[key] = {"until": numbers["until"]}
        if numbers.get("pace_until", 0) > time.time() and 0 < numbers.get("interval", 0) <= 30:
            RATE_STATE.setdefault(key, {}).update(pace_until=numbers["pace_until"], interval=numbers["interval"])


def save_rate_state(path):
    now = time.time()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({key: state for key, state in RATE_STATE.items()
                   if max(state.get("until", 0), state.get("pace_until", 0)) > now}, f)


def http(url, body=None, accept="application/json", headers=None, timeout=40, opener=None, max_bytes=None):
    """GET (or POST JSON) and return (status, text).

    Retries transient failures with backoff and waits out rate limits a bounded number of times.
    Raises Blocked when a rate limit or challenge persists."""
    h = {"User-Agent": UA, "Accept": accept}
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    host = urllib.parse.urlparse(url).netloc
    open_request = opener.open if opener else urllib.request.urlopen
    transient, challenged = 0, 0
    while True:
        throttle(host)
        req = urllib.request.Request(url, data=data, headers=h)
        try:
            with open_request(req, timeout=min(timeout, remaining())) as r:
                if getattr(r, "headers", {}).get("cf-mitigated", "").lower() == "challenge":
                    _register_limit(host, r.headers, challenged, challenge=True)
                    raise Blocked(f"HTTP {r.status} (challenge) from {host}")
                raw = r.read(max_bytes + 1) if max_bytes is not None else r.read()
                if max_bytes is not None and len(raw) > max_bytes:
                    raise ValueError(f"Response exceeds {max_bytes} bytes from {url}")
                return r.status, raw.decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            with e:
                challenge = e.headers.get("cf-mitigated", "").lower() == "challenge"
                if e.code == 429 or challenge:
                    wait = _register_limit(host, e.headers, challenged, challenge)
                    if not challenge and _can_wait(host, wait, challenged):
                        challenged += 1
                        log(f"{host}: HTTP {e.code}; waiting {wait:.0f}s "
                            f"(attempt {challenged}/{len(CHALLENGE_BACKOFF)})")
                        pause(wait)
                        continue
                    if not challenge and _retry_after(e.headers) is None:
                        _defer_host(host, RESTRICTION_COOLDOWN)
                    kind = "challenge" if challenge else "rate limit"
                    raise Blocked(f"HTTP {e.code} ({kind}) from {host} after {challenged} retries") from e
                if e.code in (401, 403, 451):
                    _defer_host(host, RESTRICTION_COOLDOWN)
                    return e.code, e.read().decode("utf-8", "ignore")
                if e.code == 503 and (wait := _retry_after(e.headers)) is not None:
                    _defer_host(host, wait)
                    if _can_wait(host, wait, transient):
                        transient += 1
                        pause(wait)
                        continue
                    raise Blocked(f"HTTP 503 (Retry-After) from {host}") from e
                if e.code in RETRY_STATUSES and transient < len(RETRY_BACKOFF):
                    pause(RETRY_BACKOFF[transient])
                    transient += 1
                    continue
                return e.code, e.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError, ConnectionError, IncompleteRead):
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


_CLOSED_POSTING = re.compile(
    r"(?i)(?:sorry[,!.]?\s+)?(?:"
    r"(?:(?:this|the|that) (?:job(?: posting)?|position|vacancy|requisition)|"
    r"the (?:job|position) you are looking for|the requested (?:job|position)) "
    r"(?:is (?:no longer (?:available|accepting applications|open)|not available|closed)|"
    r"has (?:expired|(?:already )?been (?:filled|closed|removed))|no longer exists|"
    r"is being filled)|(?:job|position|posting) not found|(?:this )?job (?:has )?expired"
    r")[.!]?"
)


def closed_posting_message(text):
    """Match explicit posting notices while ignoring scripts and incidental phrases."""
    text = re.sub(r"(?is)<template\b[^>]*>.*?</template>", "", text)
    text = re.sub(r"(?i)</(?:button|title|section)>", "\n", text)
    for line in strip_html(text).splitlines():
        if _CLOSED_POSTING.fullmatch(" ".join(line.split())):
            return "official page says posting closed"
    return None


def closed_detail(reason):
    return {"open": False, "closedReason": reason}


def closing_from_description(text):
    """Only accept explicit application deadlines; no inferred dates."""
    for line in (text or "").splitlines():
        m = re.search(r"\b(?:application deadline|applications close|closing date|apply by|last date to apply)\s*[:–-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})\b", line, re.I)
        if m:
            parsed = to_date(m.group(1))
            if parsed:
                return parsed
    return None


def jsonld_posting(page, *, strict=True):
    """Pull the schema.org JobPosting block out of an HTML page, if present."""
    blocks = re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page)
    return next(iter(extract_postings(blocks, strict=strict)), None)



TECH_ENGINEERING = re.compile(r"\b(?:data|analytics|machine learning|ml|ai|gen\s*ai|generative ai|llm|business intelligence|mlops|etl)\s+(?:\w+\s+){0,2}(?:engineer\w*|developer\w*)\b|\b(?:engineer|developer)\w*\s*[-,:/]\s*(?:data|analytics|machine learning|ml|ai|genai|llm)\b", re.I)
UNRELATED_TITLE = re.compile(r"\b(?:hr|human resources|recruitment|recruiting|talent acquisition|payroll|accounts payable|accounts receivable|customer service|help desk|desktop support|sales representative|legal|compliance officer)\b", re.I)

def title_ok(title):
    title = title or ""
    if UNRELATED_TITLE.search(title) or DATA_ONLY_BAD.search(title):
        return False
    # Only strip engineering exclusions for explicitly data/AI engineering titles.
    check = re.sub(r"\b(?:engineer\w*|developer\w*|devops)\b", "", title, flags=re.I) if TECH_ENGINEERING.search(title) else title
    return bool(title) and not TITLE_BAD.search(check) and bool(TITLE_OK.search(title) or TECH_ENGINEERING.search(title))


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
        previous_hint = None
        dates_are_ordered = True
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
                       "needsDetailLocation": not p.get("locationsText") or bool(re.search(
                           r"\b(?:multiple|\d+) locations?\b", p["locationsText"], re.I
                       )), "detail": lambda path=path: workday_detail(base, path)}
            if page * 20 + len(posts) >= total:
                if len(query_paths) != total:
                    raise ValueError(f"Workday count mismatch: {len(query_paths)} of {total}")
                break
            if len(posts) < body["limit"]:
                raise ValueError(f"Workday short page at offset {body['offset']}: {len(posts)} of {body['limit']}")
            # Only use the advertised newest-first order while observed dates support it.
            for hint in hints:
                if hint is None or (previous_hint and hint > previous_hint):
                    dates_are_ordered = False
                previous_hint = hint
            if not term and cutoff and dates_are_ordered and hints and hints[0] < cutoff:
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
    info = json.loads(text).get("jobPostingInfo")
    if not isinstance(info, dict) or not info:
        raise ValueError("Workday detail contains no posting")
    if info.get("canApply") is False:
        return closed_detail("official Workday detail no longer accepts applications")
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

    if c.get("country_location_id") or c.get("site_wide"):
        yield from oracle_inventory(c, api, detail)
        return

    # Find location facet IDs for the Mumbai metro area, then list each one newest first.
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
                locations = [r.get("PrimaryLocation", ""), *(
                    loc.get("Name") or loc.get("LocationName") for loc in r.get("secondaryLocations") or []
                )]
                yield {"title": r.get("Title", ""), "location": " | ".join(filter(None, locations)), "reqId": rid,
                       "applyLink": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}",
                       "postedDate": to_date(r.get("PostedDate")),
                       "detail": lambda rid=rid: detail(rid)}
            offset += len(reqs)
            if not reqs or offset >= item.get("TotalJobsCount", 0):
                break
            pause(PAUSE)


def oracle_inventory(c, api, detail):
    site = urllib.parse.quote(c["site"], safe="")
    country = c.get("country_location_id")
    location_filter = f"locationId={urllib.parse.quote(str(country), safe='')}," if country else ""
    query = (f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
             f"&finder=findReqs;siteNumber={site},{location_filter}sortBy=POSTING_DATES_DESC,limit=100,offset=")
    seen, expected, pages = set(), None, 0
    while expected is None or len(seen) < expected:
        item = get_json(query + str(len(seen)))["items"][0]
        total, rows = item["TotalJobsCount"], item["requisitionList"]
        if not isinstance(total, int) or total < 0 or (expected is not None and total != expected):
            raise ValueError("Oracle listing count changed or was not reported")
        expected = total
        pages += 1
        if (not rows and len(seen) < total) or len(seen) + len(rows) > total:
            raise ValueError("Oracle listing did not reconcile its pagination")
        for row in rows:
            rid, posted = str(row.get("Id") or ""), to_date(row.get("PostedDate"))
            if not rid.isdigit() or rid in seen or not posted:
                raise ValueError("Oracle listing returned an invalid, undated, or duplicate requisition")
            seen.add(rid)
            locations = [row.get("PrimaryLocation", "")]
            for loc in row.get("secondaryLocations") or []:
                name = loc.get("Name") or loc.get("LocationName")
                if not name:
                    raise ValueError("Oracle listing returned an unreadable secondary location")
                locations.append(name)
            yield {"title": row["Title"], "location": " | ".join(filter(None, locations)), "reqId": rid,
                   "applyLink": f"https://{c['host']}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}",
                   "postedDate": posted, "detail": lambda r=rid: detail(r)}
        if len(seen) < expected:
            pause(PAUSE)
    scope = "country" if country else "site"
    log(f"Oracle {scope} pagination complete: {pages} pages, {len(seen)}/{expected} jobs")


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
        expected = None
        query_ids = set()
        while start < 100:
            d = get_json(f"https://{host}/api/pcsx/search?domain={domain}&query={urllib.parse.quote(term)}"
                         f"&location={urllib.parse.quote(city)}&start={start}&sort_by=timestamp")
            data = d.get("data", {})
            positions = data.get("positions", [])
            if c.get("verify_inventory"):
                total = data.get("count")
                if type(total) is not int or total < 0 or (expected is not None and total != expected):
                    raise ValueError("Eightfold inventory count changed during pagination")
                expected = total
                ids = {p["id"] for p in positions}
                if len(ids) != len(positions) or query_ids & ids:
                    raise ValueError("Eightfold pagination repeated positions")
                query_ids.update(ids)
                if len(query_ids) > total or (len(positions) < 10 and len(query_ids) != total):
                    raise ValueError(f"Eightfold count mismatch: {len(query_ids)} of {total}")
            for p in positions:
                pid = p["id"]
                if pid in seen:
                    continue
                seen.add(pid)
                yield {"title": p.get("name", ""), "location": " | ".join(p.get("locations", [])),
                       "reqId": p.get("displayJobId") or pid, "postedDate": to_date(p.get("postedTs")),
                       "applyLink": f"https://{host}/careers/job/{pid}",
                       "detail": lambda pid=pid: eightfold_detail(host, domain, pid, c.get("workday_host"))}
            start += 10
            if len(positions) < 10 or (expected is not None and len(query_ids) == expected):
                break
            pause(PAUSE)
        if expected is not None and len(query_ids) != expected:
            raise ValueError(f"Eightfold pagination capped at {len(query_ids)} of {expected}")
        pause(PAUSE)


def eightfold_detail(host, domain, pid, workday_host=None):
    status, text = http(f"https://{host}/api/pcsx/position_details?position_id={pid}&domain={domain}&hl=en")
    if status not in (200, 404, 410):
        raise RuntimeError(f"HTTP {status}")
    d = json.loads(text).get("data") if status == 200 else None
    if not d:
        return {"open": False, "descriptionText": "", "postedDate": None}
    result = {"postedDate": to_date(d.get("postedTs")), "descriptionText": strip_html(d.get("jobDescription")),
              "open": True}
    if workday_host:
        action = d.get("positionUserActions", {}).get("applyAction") or {}
        parts = urllib.parse.urlsplit(action.get("applyUrl") or "")
        application = parts._replace(query="", fragment="").geturl()
        req = d.get("displayJobId")
        if (str(d.get("id")) != str(pid) or not req or not workday_apply_url(application, workday_host)
                or not re.search(r"_" + re.escape(req) + r"(?:-\d+)?/apply$", parts.path)):
            raise ValueError("Eightfold job has no matching official application URL")
        result.update(officialReqId=req, officialApplicationUrl=application)
    return result


SMARTRECRUITERS_APPLY = re.compile(r'<a\b[^>]*data-sr-track="apply"[^>]*>')


def smartrecruiters_public_detail(url):
    """Read structured data on a public SmartRecruiters posting."""
    status, page = http(url, accept="text/html")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}"}
    if status != 200:
        raise RuntimeError(f"SmartRecruiters detail HTTP {status}")
    reason = closed_posting_message(page)
    if reason and not SMARTRECRUITERS_APPLY.search(page):
        return closed_detail(reason)
    posted = re.search(r'<meta itemprop="datePosted" content="([^"]+)"', page)
    description = re.findall(r'(?s)<section class="job-section"[^>]*>(.*?)</section>', page)
    text = "\n".join(filter(None, map(strip_html, description)))
    if not posted or not text:
        raise ValueError("SmartRecruiters posting has no official posting date or description")
    reference = re.search(r"'jobRefCode':\s*'([^']+)'", page)
    return {"postedDate": to_date(posted[1]), "descriptionText": text,
            "officialReqId": reference[1] if reference else None}


def verify_smartrecruiters_index_row(row):
    """Require the permitted official detail to confirm each indexed opening."""
    status, page = http(row["applyLink"], accept="text/html", timeout=8, max_bytes=2_000_000)
    if status != 200 or not SMARTRECRUITERS_APPLY.search(page):
        return None
    posted = re.search(r'<meta itemprop="datePosted" content="([^"]+)"', page)
    city = re.search(r'<meta itemprop="addressLocality" content="([^"]+)"', page)
    country = re.search(r'<meta itemprop="addressCountry" content="(?:India|IN)"', page)
    title = re.search(r'<h1\b[^>]*itemprop="title"[^>]*>(.*?)</h1>', page, re.S)
    if not (posted and city and country and title) or to_date(posted[1]) != row["postedDate"]:
        return None
    location = html.unescape(city[1]) + ", India"
    if not location_ok(location):
        return None
    description = re.findall(r'(?s)<section class="job-section"[^>]*>(.*?)</section>', page)
    return {"title": strip_html(title[1]), "location": location,
            "descriptionText": "\n".join(filter(None, map(strip_html, description))),
            "detailCheckedAt": _utcnow().isoformat(timespec="seconds")}


def nielseniq_public_board(c):
    yield from html_job_board(
        c, cards=r'(<article class="[^"]*\bcareer_job\b[^"]*">.*?</article>)',
        link=r'href="(https://jobs\.smartrecruiters\.com/NielsenIQ/[0-9]+[^"]*)"',
        title=r'<h5 class="entry-title">(.*?)</h5>',
        location=r'<div class="card-tax label-class">\s*<span class="tax-term">(.*?)</span>',
        detail_path=r'/NielsenIQ/[0-9]+(?:-[^/]+)?',
        next_page=r'<a class="next page-numbers" href="([^"]+)"',
        detail=smartrecruiters_public_detail,
        detail_origin=("https", "jobs.smartrecruiters.com"),
        listing_path=r'/global/en/jobs/(?:page/[0-9]+/)?',
        requisition=r'jobs\.smartrecruiters\.com/NielsenIQ/([0-9]+)',
    )


def experian_next_page(url, page):
    link = re.search(r'href="javascript:pagination\(([0-9]+)\)" aria-label="Next pagination page"', page)
    if link:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        query["page"] = link[1]
        return parts._replace(query=urllib.parse.urlencode(query)).geturl()
    return None


def experian_public_board(c):
    yield from html_job_board(
        c, cards=r'(<div class="attrax-vacancy-tile\s+.*?)(?=<div class="attrax-vacancy-tile\s+|\Z)',
        link=r'<a[^>]*class="attrax-vacancy-tile__title[^"]*" href="([^"]+)"',
        title=r'<a[^>]*class="attrax-vacancy-tile__title[^"]*"[^>]*>(.*?)</a>',
        location=r'<div class="attrax-vacancy-tile__location-freetext[^"]*">\s*<p[^>]*>.*?</p>\s*<p[^>]*>(.*?)</p>',
        detail_path=r'/job/[^/]+-jid-[0-9]+',
        next_page=experian_next_page,
        detail=jsonld_detail,
        requisition=r'<p class="attrax-vacancy-tile__reference-value[^"]*">(.*?)</p>',
    )


def hm_public_board(c):
    status, html_page = http(c["career_url"], accept="text/html")
    nonce = re.search(r'createNonceMiddleware\(\s*"([^"]+)"', html_page)
    if status != 200 or not nonce:
        raise RuntimeError(f"H&M search page HTTP {status} or missing public search nonce")
    endpoint = urllib.parse.urljoin(c["career_url"], "/in-en/wp-json/hm/v1/sr/jobs/search")
    page = 1
    seen = set()
    total = None
    while True:
        status, body = http(endpoint, body={"locations": ["cou:in"], "workAreas": [], "contractType": [],
                                            "fulltext": "", "order_by": "", "page": page},
                            headers={"X-WP-Nonce": nonce[1]})
        if status != 200:
            raise RuntimeError(f"H&M public search HTTP {status}")
        payload = json.loads(body)
        if total is None:
            total = payload["total"]
        jobs = payload["jobs"]
        if payload["page"] != page or payload["total"] != total or (not jobs and len(seen) < total):
            raise ValueError("H&M public search pagination changed during collection")
        for job in jobs:
            listing_id = job["sr_id"]
            if listing_id in seen:
                raise ValueError(f"H&M public search repeated posting {listing_id}")
            seen.add(listing_id)
            if job["posting_status"] != "PUBLIC":
                continue
            link = urllib.parse.urlsplit(job["apply_on_web_url"])
            if ((link.scheme, link.netloc) != ("https", "jobs.smartrecruiters.com")
                    or not re.fullmatch(r"/HMGroup/[0-9]+(?:-[^/]+)?", link.path)):
                raise ValueError("H&M search returned an unexpected public posting URL")
            detail_url = link._replace(query="", fragment="").geturl()
            yield {"reqId": job["ref_number"], "title": job["title"],
                   "location": ", ".join(filter(None, (job["city"], job["region"], job["country"]))),
                   "postedDate": None, "applyLink": detail_url,
                   "detail": lambda url=detail_url: smartrecruiters_public_detail(url)}
        if len(seen) >= total:
            if len(seen) != total:
                raise ValueError("H&M public search exceeded its advertised total")
            log(f"H&M public search pagination complete: {page} pages, {total} results")
            break
        page += 1
        pause(PAUSE)


def smartrecruiters(c):
    if c.get("public_board") == "hm":
        yield from hm_public_board(c)
        return
    if c.get("public_board") == "experian":
        yield from experian_public_board(c)
        return
    if c.get("public_board") == "nielseniq":
        yield from nielseniq_public_board(c)
        return
    slug = c["slug"]
    offset = 0
    expected_total = None
    seen = set()
    while True:
        payload = get_json(public_boards.endpoint("smartrecruiters", c, offset=offset))
        page, total = public_boards.rows("smartrecruiters", payload)
        if offset and total != expected_total:
            raise ValueError(f"SmartRecruiters inventory changed during pagination: {expected_total} to {total}")
        expected_total = total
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
    rows, _ = public_boards.rows("lever", get_json(public_boards.endpoint("lever", c)))
    for p in rows:
        cats = p.get("categories") or {}
        loc = " | ".join([cats.get("location", "")] + (cats.get("allLocations") or []))
        if str(p.get("workplaceType", "")).lower() == "remote" and re.search(r"\bindia\b", loc, re.I):
            loc = "Remote India | " + loc
        text = (p.get("descriptionPlain") or strip_html(p.get("description"))) + "\n" + "\n".join(
            f"{l.get('text', '')}\n{strip_html(l.get('content', ''))}" for l in p.get("lists") or ())
        posted = to_date(p.get("createdAt"))
        yield {"title": p.get("text", ""), "location": loc, "reqId": p["id"], "postedDate": posted,
               "applyLink": p.get("hostedUrl"), "detailInline": True,
               "detail": lambda text=text, posted=posted: {"postedDate": posted, "descriptionText": text, "open": True}}


def greenhouse(c):
    rows, _ = public_boards.rows("greenhouse", get_json(public_boards.endpoint("greenhouse", c)))
    for p in rows:
        text = strip_html(html.unescape(p.get("content") or ""))
        posted = to_date(p.get("first_published"))
        yield {"title": p.get("title", ""), "location": (p.get("location") or {}).get("name", ""), "reqId": p["id"],
               "postedDate": posted, "applyLink": p.get("absolute_url"), "detailInline": True,
               "detail": lambda text=text, posted=posted: {"postedDate": posted, "descriptionText": text, "open": True}}


def ashby(c):
    rows, _ = public_boards.rows("ashby", get_json(public_boards.endpoint("ashby", c)))
    for row in rows:
        url = row["jobUrl"]
        if not public_boards.is_job_url("ashby", c["slug"], url):
            raise ValueError("Ashby listing has an unrecognized canonical job URL")
        job_id = urllib.parse.urlsplit(url).path.strip("/").rsplit("/", 1)[-1]
        posted = to_date(row.get("publishedAt"))
        description = row.get("descriptionPlain") or strip_html(row.get("descriptionHtml"))
        yield {"title": row["title"], "location": public_boards.ashby_location(row), "reqId": job_id,
               "postedDate": posted, "applyLink": url, "detailInline": True,
               "detail": lambda description=description, posted=posted: {
                   "postedDate": posted, "descriptionText": description, "open": True,
               }}


def amazon(c):
    seen = set()
    city, state = "Mumbai", "Maharashtra"
    for term in c.get("search_terms", SEARCH_TERMS):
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


SF_JOB_PATH = re.compile(r"/(?:(?:Nomura|PayU)/)?job/[^/]+/([0-9]+)(?:-[a-z]{2}_[A-Z]{2})?/?$")
SF_DESCRIPTION = re.compile(r'<span\b[^>]*\bitemprop="description"[^>]*>', re.I)


class SuccessFactorsJobRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a same-host job permalink to its canonical job detail under RobotsPolicy."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = map(urllib.parse.urlsplit, (req.full_url, newurl))
        if (new.scheme == "https" and old.netloc == new.netloc
                and SF_JOB_PATH.fullmatch(old.path) and SF_JOB_PATH.fullmatch(new.path)):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def sf_detail(url, opener, *, employer=None):
    pause(PAUSE)
    status, page = http(url, accept="text/html", opener=opener)
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}"}
    if status != 200:
        raise RuntimeError(f"SuccessFactors detail HTTP {status}")

    def label(pattern):
        field = re.search(r'(?is)class="joblayouttoken-label"[^>]*>\s*(?:' + pattern
                          + r'):\s*(?:&nbsp;)?\s*</span>\s*<span[^>]*>(.*?)</span>', page)
        return strip_html(field[1]) if field else ""

    def meta(name):
        field = re.search(r'<meta itemprop="' + name + r'" content="([^"]*)"', page)
        return html.unescape(field[1]) if field else ""

    if employer:
        company = label("Company")
        if not company:
            raise ValueError("SuccessFactors detail has no employer label")
        if company.casefold() != employer.casefold():
            return {"open": False}

    descriptions = []
    for start in SF_DESCRIPTION.finditer(page):
        depth = 1
        for token in re.finditer(r'</?span\b[^>]*>', page[start.end():], re.I):
            depth += -1 if token[0].startswith("</") else 1
            if depth == 0:
                descriptions.append(strip_html(page[start.end():start.end() + token.start()]))
                break
    description = "\n".join(filter(None, descriptions))
    if not description:
        if reason := closed_posting_message(page):
            return closed_detail(reason)
        raise ValueError("SuccessFactors detail has no job description")
    req = label(r"Req ID|Request ID|Job Id|Requisition Number")
    if not req:
        number = re.search(r"\bJob (?:Number|ID)\s*[:#]?\s*(\d+)", description, re.I)
        req = number[1] if number else ""
    us_locale = bool(re.search(r'<html\b[^>]*\blang="en-US"', page, re.I))
    dates = []
    for field, alternate in (("datePosted", "Posting Start Date"), ("validThrough", "Posting End Date")):
        raw = meta(field) or label(alternate)
        fmt = "%a %b %d %H:%M:%S %Z %Y"
        if "/" in raw:
            order = "%m/%d" if us_locale else "%d/%m"
            fmt = order + ("/%y" if len(raw.rsplit("/", 1)[-1]) == 2 else "/%Y")
        try:
            date = dt.datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            date = to_date(raw)
        dates.append(date)
    location = label(r"Job Location|Location") or meta("addressLocality") or meta("streetAddress")
    if not location_ok(location):
        stated = re.search(r"(?im)^Location:\s*([^\n]+)", description)
        if stated and location_ok(stated[1]):
            location = stated[1].strip()
    title = re.search(r'(?is)<span\b[^>]*\bitemprop="title"[^>]*>(.*?)</span>', page)
    return {"descriptionText": description, "postedDate": dates[0], "closingDate": dates[1],
            "location": location if location_ok(location) else "", "officialReqId": req,
            **({"title": strip_html(title[1])} if title else {})}


def sf_public(c):
    origin = "https://" + c["host"]
    opener = urllib.request.build_opener(RobotsPolicy(), SuccessFactorsJobRedirect())
    seen, canonical_seen = set(), set()
    for href, title, location, posted in sf_public_rows(c, origin, opener):
        url = urllib.parse.urljoin(origin, href)
        parts = urllib.parse.urlsplit(url)
        match = SF_JOB_PATH.fullmatch(parts.path)
        if f"{parts.scheme}://{parts.netloc}" != origin or not match or parts.query or parts.fragment:
            raise ValueError("Unexpected SuccessFactors job URL")
        if match[1] in seen:
            continue
        seen.add(match[1])
        if c.get("sitemap_city_pattern"):
            posting = sf_detail(url, opener, employer=c.get("detail_employer"))
            if not posting.get("open", True):
                continue
            if not location_ok(posting.get("location", "")) or not posting.get("postedDate") or not posting.get("officialReqId"):
                raise ValueError("SuccessFactors detail does not confirm location, posting date and requisition")
            req_id = posting["officialReqId"]
            if req_id in canonical_seen:
                continue
            canonical_seen.add(req_id)
            yield {"reqId": req_id, "title": posting.get("title") or title, "location": posting["location"],
                   "postedDate": posting["postedDate"], "applyLink": url, "detailInline": True,
                   "detail": lambda posting=posting: posting}
        else:
            yield {"reqId": match[1], "title": title, "location": location, "postedDate": posted,
                   "applyLink": url, "detail": lambda url=url: sf_detail(url, opener, employer=c.get("detail_employer"))}


def sf_public_rows(c, origin, opener):
    if c["public_route"] == "sitemap":
        status, page = http(origin + "/sitemap.xml", accept="application/xml", opener=opener)
        if status != 200:
            raise RuntimeError(f"SuccessFactors sitemap HTTP {status}")
        root = ElementTree.fromstring(page)
        if root.tag == "rss":
            for item in root.findall("./channel/item"):
                location = item.findtext("{http://base.google.com/ns/1.0}location", "")
                title = item.findtext("title", "").removesuffix(f" ({location})")
                if location_ok(location) and title_ok(title):
                    yield item.findtext("link", ""), title, location, None
        else:
            if c.get("sitemap_city_pattern") and root.tag.rsplit("}", 1)[-1] != "urlset":
                raise ValueError("SuccessFactors sitemap has no job URL set")
            city_pattern = c.get("sitemap_city_pattern", r"([^-]+)-(.+)")
            for item in root.findall("./{*}url/{*}loc"):
                href = item.text or ""
                path = urllib.parse.urlsplit(href).path
                match = SF_JOB_PATH.fullmatch(path)
                if not match:
                    continue
                slug = urllib.parse.unquote(path.rstrip("/").rsplit("/", 2)[-2])
                fields = re.fullmatch(city_pattern, slug, re.I)
                if fields:
                    location, title = (part.replace("-", " ") for part in fields.groups())
                    if location_ok(location) and title_ok(title):
                        yield href, title, location, None
        return

    category = c.get("category_path")
    cities = [""] if category else c.get("search_locations", CITY_TERMS)
    for city in cities:
        offset = 0
        while True:
            if category:
                path = category + (f"{offset}/" if offset else "")
                query = {"q": "", "sortColumn": "referencedate", "sortDirection": "desc"}
            else:
                path = "/search/"
                query = {"q": "", "locationsearch": city}
                if offset:
                    query["startrow"] = offset
            url = origin + path + "?" + urllib.parse.urlencode(query)
            status, page = http(url, accept="text/html", opener=opener)
            if status != 200:
                raise RuntimeError(f"SuccessFactors search HTTP {status}")
            rows = re.findall(r'(?s)<tr class="data-row">(.*?)</tr>', page)
            counts = re.search(r'Results\s*<b>([\d,]+)\s*[-–]\s*([\d,]+)</b>\s*of\s*<b>([\d,]+)</b>', page)
            if c.get("search_tiles"):
                if not offset and re.search(r"(?i)no (?:open positions|jobs|results)", page) and 'class="job-tile ' not in page:
                    break
                counts = re.search(r"Showing ([0-9,]+) to [0-9,]+ of ([0-9,]+) Jobs", page)
                tiles = re.findall(r'(?s)<li class="job-tile (.*?)(?=<li class="job-tile |</ul>\s*<)', page)
                if not counts:
                    raise ValueError("SuccessFactors tiles have no result count")
                start, total = (int(v.replace(",", "")) for v in counts.groups())
                end = offset + len(tiles)
                if start != offset + 1 or not tiles or end > total:
                    raise ValueError("SuccessFactors tiles do not match the advertised page")
                for tile in tiles:
                    link = re.search(r'\bdata-url="([^"]+)"', tile)
                    title = re.search(r'(?s)<a class="jobTitle-link[^"]*"[^>]*>(.*?)</a>', tile)
                    loc = re.search(r'(?s)<div id="job-[0-9]+-desktop-section-(?:location|city)-value">(.*?)</div>', tile)
                    date = re.search(r'(?s)<div id="job-[0-9]+-desktop-section-date-value">(.*?)</div>', tile)
                    if not (link and title and loc):
                        raise ValueError("SuccessFactors tile has missing fields")
                    yield (html.unescape(link[1]), strip_html(title[1]), strip_html(loc[1]),
                           to_date(strip_html(date[1])) if date else None)
                if end == total:
                    break
                offset = end
                pause(PAUSE)
                continue
            if not offset and 'id="noresults"' in page:
                break
            if not counts:
                raise ValueError("SuccessFactors search has no result count")
            start, end, total = (int(value.replace(",", "")) for value in counts.groups())
            if start != offset + 1 or end - offset != len(rows) or end > total or end <= offset:
                raise ValueError("SuccessFactors search result count does not match its page")
            for row in rows:
                title = re.search(r'<a href="([^"]+)" class="jobTitle-link">(.*?)</a>', row, re.S)
                location = re.search(r'<span class="jobLocation">(.*?)</span>', row, re.S)
                posted = re.search(r'<span class="jobDate">(.*?)</span>', row, re.S)
                if not (title and location):
                    raise ValueError("SuccessFactors search row is missing required fields")
                job_title = strip_html(title[2])
                if c.get("talent_community_title") == job_title:
                    continue
                yield html.unescape(title[1]), job_title, strip_html(location[1]), to_date(strip_html(posted[1])) if posted else None
            if end == total:
                break
            offset = end
            pause(PAUSE)
        pause(PAUSE)


def sf_rss(c):
    """SAP SuccessFactors career sites publish an official RSS feed per search (max 20 items each)."""
    if c.get("public_route"):
        yield from sf_public(c)
        return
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
        loc = (re.search(r'class="section3__job-info"[^>]*>(.*?)</span>', block, re.S)
               or re.search(r'class="[^"]*job-location[^"]*"[^>]*>(.*?)</(?:span|div|p)>', block, re.S))
        out.append((link, strip_html(title.group(1)) if title else "", strip_html(loc.group(1)) if loc else ""))
    return out


def radancy(c):
    """Radancy/TalentBrew career sites: the search page's own results endpoint, then JSON-LD on each job page."""
    if c.get("country_board"):
        yield from radancy_country_board(c)
        return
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
                   "postedDate": None, "applyLink": full, "detail": lambda full=full: jsonld_detail(full, strict=c.get("strict_job_jsonld", True))}
        pause(PAUSE)


def radancy_country_board(c):
    """Walk the site's public country results and reconcile the advertised total."""
    origin = f"https://{c['host']}"
    board = c["country_board"].rstrip("/")
    strict = c.get("strict_job_jsonld", True)
    seen = set()
    advertised = None
    for number in range(1, 101):
        path = board if number == 1 and c.get("board_first_page_unpaged") else f"{board}/{number}"
        status, page = http(origin + path, accept="text/html")
        if status != 200:
            raise RuntimeError(f"Country listing HTTP {status} on page {number}")
        section = re.search(r'<section\b[^>]*\bid="search-results"[^>]*>(.*?)</section>', page, re.S)
        if not section:
            raise ValueError("Country listing has no search-results section")
        metadata = dict(re.findall(r'data-(total-results|total-pages|current-page)="(\d+)"', section[0]))
        total, pages, current = (int(metadata[key]) for key in ("total-results", "total-pages", "current-page"))
        if advertised is None:
            advertised = (total, pages)
        if (total, pages) != advertised or current != number or pages > 100:
            raise ValueError(f"Inconsistent country listing pagination on page {number}")
        rows = radancy_results(section[1])
        if not rows and total:
            raise ValueError(f"Country listing page {number} has no jobs")
        for link, title, location in rows:
            if link in seen:
                raise ValueError(f"Repeated country listing job: {link}")
            seen.add(link)
            full = f"{origin}{link}"
            if c.get("workday_host") and location_ok(location):
                detail = jsonld_detail(full, strict=strict, workday_host=c["workday_host"])
                if not detail["open"]:
                    continue
                rid = str(detail.get("officialReqId") or "")
                application = detail.get("officialApplicationUrl")
                if not rid or not application or not urllib.parse.urlsplit(application).path.endswith(f"_{rid}/apply"):
                    raise ValueError(f"Missing matching Workday requisition and apply URL on {full}")
                yield {"title": detail["title"], "location": detail["location"] or location, "reqId": rid,
                       "postedDate": detail["postedDate"], "applyLink": application.removesuffix("/apply"),
                       "detailInline": True, "detail": lambda detail=detail: detail}
                pause(PAUSE)
            else:
                yield {"title": title, "location": location, "reqId": link.rsplit("/", 1)[-1],
                       "postedDate": None, "applyLink": full,
                       "detail": lambda full=full: jsonld_detail(full, strict=strict)}
        if number >= pages:
            if len(seen) != total:
                raise ValueError(f"Country listing count mismatch: {len(seen)} of {total}")
            return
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
    selected_fields = c.get("selected_fields", {"country": [c.get("country_facet", "India")]})
    seen, offset, size = set(), 0, 50
    seen_pages = set()
    while offset < 10000:
        body = {"lang": f"{lang}_{country}", "deviceType": "desktop", "country": country, "pageName": "search-results",
                "ddoKey": "refineSearch", "sortBy": "Most recent", "subsearch": "", "from": offset, "jobs": True,
                "counts": True, "all_fields": list(dict.fromkeys(("country", "city", *selected_fields))), "size": size, "clearAll": False,
                "jdsource": "facets", "isSliderEnable": False, "pageId": page_id, "siteType": "external",
                "keywords": "", "global": True, "selected_fields": selected_fields,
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
            url_id = str(j[c["job_url_field"]]) if c.get("job_url_field") else jid
            full = f"https://{host}/{locale}/job/{urllib.parse.quote(url_id)}"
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
                       "detail": lambda link=link: jsonld_detail(
                           link, fallback=siemens_posting if host == "jobs.siemens.com" else None)}
            if not articles or not new:
                break
            offset += len(articles)
            pause(PAUSE)
        pause(PAUSE)


def siemens_posting(url, page):
    fields = {
        strip_html(label): strip_html(value)
        for label, value in re.findall(
            r'class="article__content__view__field__label"[^>]*>(.*?)</div>'
            r'\s*<div class="article__content__view__field__value"[^>]*>(.*?)</div>',
            page, re.S,
        )
    }
    job_id = urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    if fields.get("Job ID") != job_id:
        return None
    try:
        posted = dt.datetime.strptime(fields.get("Posted since", ""), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None
    title = re.search(r'<meta property="og:title" content="([^"]+)"', page)
    description = re.search(
        r'id="section1__content"[^>]*>.*?class="article__content__view__field__value"[^>]*>(.*?)</article>',
        page, re.S,
    )
    if title and description and strip_html(description[1]):
        return {"title": strip_html(title[1]), "datePosted": posted, "description": description[1],
                "identifier": job_id}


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
                 accept="application/json, text/html")
    jobs = d.get("jobsList") or []
    for j in jobs:
        loc = f"{j.get('city', '')}, {j.get('country', '')} | {j.get('additionalLocations') or ''}"
        full = f"https://{host}{j['jcrURL']}"
        yield {"title": j.get("postingTitle", ""), "location": loc, "reqId": j.get("jobRequisitionId"),
               "postedDate": to_date(j.get("postedDate")), "applyLink": full,
               "detail": lambda full=full: jsonld_detail(full, strict=False)}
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


def citi_mumbai(c):
    yield from html_job_board(
        c, cards=r'<li class="sr-job-item">(.*?)</li>',
        link=r'class="sr-job-item__link" href="([^"]+)"[^>]*>', title=r'class="sr-job-item__link"[^>]*>(.*?)</a>',
        location=r'class="[^"]*sr-job-location">(.*?)</span>', detail_path=r'/job/[^/]+/[^/]+/\d+/\d+',
        next_page=r'<a class="next" href="([^"]+)"', detail=jsonld_detail,
        listing_path=re.escape(urllib.parse.urlsplit(c["career_url"]).path) + r'(?:/\d+)?',
        total_count=r'data-total-results="([0-9,]+)"',
    )


def novartis(c):
    yield from html_job_board(
        c, cards=r'<tr class="(?:even|odd)"[^>]*>(.*?)</tr>',
        link=r'views-field-field-job-title"><a href="([^"]+)"',
        title=r'views-field-field-job-title"><a [^>]*>(.*?)</a>',
        location=r'views-field-field-job-work-location">(.*?)</td>',
        detail_path=r'/careers/career-search/job/details/req-[^/]+',
        next_page=r'<a href="([^"]+)"[^>]*rel="next"', detail=jsonld_detail,
        total_count=r'Showing ([0-9,]+) results',
        posted=r'views-field-field-job-posted-date">(.*?)</td>',
    )


def next_flight_state(page):
    chunks = re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page)
    return "".join(json.loads(chunk) for chunk in chunks)


def equifax(c):
    """Read the search state from Equifax's server-rendered jobs page."""
    url = urllib.parse.urlsplit(c["career_url"])
    if (url.scheme, url.netloc, url.path) != ("https", c["host"], "/en/jobs/"):
        raise ValueError("Unexpected Equifax search URL")
    query = dict(urllib.parse.parse_qsl(url.query))
    decoder = json.JSONDecoder()
    seen = set()
    inventory = []
    expected = None
    for number in range(1, 101):
        query["page"] = number
        search = url._replace(query=urllib.parse.urlencode(query)).geturl()
        status, page = http(search, accept="text/html", max_bytes=4_000_000)
        if status != 200:
            raise RuntimeError(f"Equifax search HTTP {status}")
        state = next_flight_state(page)
        searches = []
        for match in re.finditer(r'\{"jobs":\[', state):
            payload, _ = decoder.raw_decode(state, match.start())
            if {"totalJobs", "totalPages", "currentPage", "pageSize"} <= payload.keys():
                searches.append(payload)
        if len(searches) != 1:
            raise ValueError("Equifax search has no unique job inventory")
        result, = searches
        total, pages, size = (result[key] for key in ("totalJobs", "totalPages", "pageSize"))
        rows = result["jobs"]
        if (type(total) is not int or total < 0 or type(size) is not int or size < 1
                or result["currentPage"] != number
                or (pages != (total + size - 1) // size and (total, pages) != (0, 1))
                or (expected is not None and expected != (total, size))
                or len(rows) != min(size, total - len(seen))):
            raise ValueError("Equifax search pagination does not match the advertised inventory")
        expected = total, size
        for row in rows:
            rid = row["id"]
            detail = urllib.parse.urlsplit(urllib.parse.urljoin(search, row["url"]))
            match = re.fullmatch(r"/en/jobs/(j[0-9]+)/[^/]+/", detail.path, re.I)
            if ((detail.scheme, detail.netloc) != (url.scheme, url.netloc) or detail.query or detail.fragment
                    or not match or match[1].casefold() != rid.casefold()
                    or row["reference"].casefold() != rid.casefold() or rid.casefold() in seen
                    or not row["title"].strip()):
                raise ValueError("Equifax search returned an invalid or repeated requisition")
            seen.add(rid.casefold())
            inventory.append((rid, detail.geturl(), row["title"]))
        if len(seen) == total:
            break
        pause(PAUSE)
    else:
        raise ValueError("Equifax search exceeded the page limit")
    for rid, detail_url, title in inventory:
        def detail(rid=rid, detail_url=detail_url):
            job = jsonld_detail(detail_url)
            if job["open"] and str(job.get("officialReqId", "")).casefold() != rid.casefold():
                raise ValueError("Equifax detail did not match the listed requisition")
            return job

        yield {"title": title, "reqId": rid, "location": "", "postedDate": None,
               "applyLink": detail_url, "detail": detail}


def wtw(c):
    yield from html_job_board(
        c, cards=r'<tr role="link"[^>]*data-job-url="[^"]+"[^>]*>(.*?)</tr>',
        link=r'<a id="link_job_title_[^"]+"[^>]*href="([^"]+)"',
        title=r'<a id="link_job_title_[^"]+"[^>]*>(.*?)</a>',
        location=r'<td class="job-search-results-location">(.*?)</td>',
        detail_path=r'/jobs/[^/]+',
        next_page=r'<a rel="next"[^>]*href="([^"]+)"', detail=jsonld_detail,
    )


def hdfc_life(c):
    """Read the public job search using the envelope supplied by the careers site's client."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    status, script = http(urllib.parse.urljoin(c["career_url"], "js/custom.js"), accept="*/*")
    if status != 200:
        raise RuntimeError(f"HDFC Life careers script HTTP {status}")

    def envelope(token_name, iv_name):
        match = re.search(rf'var {token_name}\s*=\s*"([^"]+)";\s*var {iv_name}\s*=\s*"([^"]+)"', script)
        if match is None:
            raise ValueError("HDFC Life careers envelope is missing from the public client")
        return match.groups()

    def decode64(value):
        return base64.b64decode(value + "=" * (-len(value) % 4), validate=True)

    def read(endpoint, params, token, iv):
        cipher = AESGCM(token[:32].encode())
        payload = base64.b64encode(cipher.encrypt(decode64(iv), json.dumps(params).encode(), None)).decode()
        data = get_json(f"https://{c['api_host']}/career-portal/{endpoint}",
                        {"token": token, "iv": iv, "payload": payload})["data"]
        cipher = AESGCM(data["token"][:32].encode())
        result = json.loads(cipher.decrypt(decode64(data["iv"]), decode64(data["payload"]), None))
        return result["results"]

    def detail(rid):
        row = read("get-job-descriptions", {"reqId": rid}, *detail_envelope)
        if str(row.get("REQID")) != rid:
            raise ValueError("HDFC Life job detail did not match the listing")
        sections = row["JOBDESCRIPTION"]["results"]
        description = "\n".join(
            strip_html(section["HEADER"]) + "\n" + strip_html(section["VALUE"])
            for section in sections if section.get("HEADER") and section.get("VALUE")
        )
        return {"descriptionText": description}

    request = re.search(r'var jobCardReqBody = `(\{\s*"jobRole": "All".*?\})`;', script, re.S)
    if request is None:
        raise ValueError("HDFC Life careers request template is missing")
    groups = read("get-open-requisition", json.loads(request[1]), *envelope("jobCardToken", "jobCardIv"))
    detail_envelope = envelope("jobDetails", "jobResultIv")
    seen = set()
    for group in groups["results"]:
        for row in group["REQUISITION"]["results"]:
            rid, title = str(row["REQID"]), strip_html(row["DESIGNATION"])
            if not re.fullmatch(r"[0-9]+", rid) or rid in seen or not title:
                raise ValueError("HDFC Life returned an invalid or duplicate requisition")
            seen.add(rid)
            location = " | ".join(dict.fromkeys(filter(None, (row.get("CITY"), row.get("LOC_NAME")))))
            query = urllib.parse.urlencode({"jobRole": row.get("JOB_ROLE") or " ", "location": "", "reqId": rid})
            yield {"title": title, "location": location, "reqId": rid, "postedDate": None,
                   "applyLink": f"{c['career_url']}?{query}", "detail": lambda rid=rid: detail(rid)}


def employer_xml_feed(c):
    """Read a reviewed employer's job XML feed."""
    host = c["host"]
    url = c["feed_url"]
    if (parts := urllib.parse.urlsplit(url)).scheme != "https" or parts.netloc != host:
        raise ValueError("Unexpected official job feed URL")
    status, body = http(url, accept="application/xml", max_bytes=20_000_000)
    if status != 200:
        raise RuntimeError(f"Official job feed HTTP {status} from {url}")
    if re.search(r"<!\s*(?:doctype|entity)\b", body, re.I):
        raise ValueError("Job feed contains a prohibited XML declaration")
    source = ElementTree.fromstring(body)
    if source.tag != "source" or source.findtext("publisher") != c["publisher"]:
        raise ValueError("Unexpected official job feed format")
    seen = {}
    for job in source.findall("job"):
        rid = job.findtext(c["id_tag"], "")
        title = job.findtext("title", "")
        posted = to_date(job.findtext("date"))
        link = job.findtext("url", "")
        parts = urllib.parse.urlsplit(link)
        match = re.fullmatch(c["job_path"], parts.path, re.I)
        if (not re.fullmatch(c["id_pattern"], rid) or not title or not posted
                or (parts.scheme, parts.netloc) != ("https", host)
                or not match or match[1].casefold() != rid.casefold()):
            raise ValueError(f"Official job feed returned invalid fields for requisition {rid!r}")
        location = ", ".join(filter(None, (job.findtext("city"), job.findtext("state"), job.findtext("country"))))
        description = strip_html(job.findtext("description"))
        record = (title, posted, link, location, description)
        if rid in seen:
            if seen[rid] != record:
                raise ValueError(f"Official job feed returned conflicting records for requisition {rid}")
            continue
        seen[rid] = record
        yield {"title": title, "location": location, "reqId": rid, "postedDate": posted, "applyLink": link,
               "detailInline": True, "detail": lambda description=description: {"descriptionText": description}}



def servicenow(c):
    yield from employer_xml_feed({
        "host": c["host"], "publisher": "ServiceNow", "id_tag": "apijobid",
        "id_pattern": r"(?:jbr)?[0-9]+", "job_path": r"/jobs/((?:jbr)?[0-9]+)/[^/]+/?",
        "feed_url": f"https://{c['host']}/jobs/xml/?rss=true",
    })


def atlassian_detail(url):
    status, page = http(url, accept="text/html")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}"}
    if status != 200:
        raise RuntimeError(f"Atlassian job detail HTTP {status}")
    heading = page.find('"type":"jobPostingSubheading"')
    if heading == -1:
        raise ValueError("Atlassian detail has no job information")
    decoder = json.JSONDecoder()

    def text_nodes(node):
        if node.get("nodeType") == "text":
            return node.get("value", "")
        children = [text_nodes(child) for child in node.get("content", [])]
        return (" " if node.get("nodeType") == "paragraph" else "\n").join(filter(None, children))

    sections = []
    for match in re.finditer(r'"type":"bodyContent","parameters":', page[heading:]):
        params, _ = decoder.raw_decode(page, heading + match.end())
        body = params.get("body", {}).get("value")
        if isinstance(body, dict):
            sections.append(text_nodes(body))
    description = "\n".join(filter(None, sections)).strip()
    if not description:
        raise ValueError("Atlassian detail has no job description")
    return {"descriptionText": description}


def atlassian(c):
    """Read the employer's complete server-rendered careers table."""
    yield from html_job_board(
        c, cards=r'<tr\b[^>]*>(?:(?!</tr>).)*?<a\b([^>]*href="/company/careers/details/\d+"[^>]*>.*?)</tr>',
        link=r'href="([^"]+)"', title=r'>(.*?)</a>',
        location=r'</td>\s*<td[^>]*>(.*?)</td>',
        detail_path=r'/company/careers/details/\d+',
        total_count=r'([0-9,]+) jobs</', next_page=lambda *_: None,
        detail=atlassian_detail,
    )


def npci(c):
    """Read NPCI's public Zoho Recruit inventory embedded in its careers page."""
    board = c["career_url"].rstrip("/")
    status, page = http(board + "/", accept="text/html")
    if status != 200:
        raise RuntimeError(f"NPCI careers HTTP {status}")
    inventory = re.search(r'<input\b[^>]*?value="([^"]*)"\s+id="jobs"\s*/?>', page)
    if inventory is None:
        raise ValueError("NPCI careers page has no jobs inventory")
    jobs = json.loads(html.unescape(inventory[1]))
    if not isinstance(jobs, list):
        raise ValueError("NPCI jobs inventory is not a list")
    seen = set()
    for job in jobs:
        if job.get("Publish") is not True:
            continue
        rid, title = job["id"], job["Posting_Title"]
        if not re.fullmatch(r"[0-9]+", rid) or rid in seen or not title:
            raise ValueError("NPCI careers returned an invalid or duplicate job")
        seen.add(rid)
        locations = [job.get("City"), *(job.get("Job_Location") or [])]
        location = " | ".join(dict.fromkeys(loc for loc in locations if loc))
        description = strip_html(job.get("Job_Description"))
        slug = urllib.parse.quote(re.sub(r"[^\w-]+", "-", title).strip("-"))
        yield {"title": title, "location": location, "reqId": rid,
               "postedDate": to_date(job.get("Date_Opened")),
               "applyLink": f"{board}/{rid}/{slug}?source=CareerSite",
               "detailInline": True, "detail": lambda description=description: {"descriptionText": description}}


def html_job_board(c, *, cards, link, title, location, detail_path, next_page, detail,
                   remaining_count=None, requisition=None, detail_origin=None, listing_path=None,
                   total_count=None, posted=None, empty_marker=None, detail_base=None):
    start = c["career_url"]
    origin = urllib.parse.urlsplit(start)
    detail_origin = detail_origin or (origin.scheme, origin.netloc)
    listing_path = listing_path or re.escape(origin.path)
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
        if len(seen_pages) == 1 and total_count:
            count = re.search(total_count, page)
            if not count:
                raise ValueError("Listing has no advertised job count")
            expected_total = int(count[1].replace(",", ""))
        if not job_cards:
            if len(seen_pages) == 1 and (expected_total == 0 or
                                         (empty_marker and re.search(empty_marker, page, re.S))):
                return
            raise ValueError("Listing contains no recognized job cards")
        if len(seen_pages) == 1 and remaining_count:
            count = re.search(remaining_count, page)
            if count:
                expected_total = len(job_cards) + int(count[1].replace(",", ""))
        new_jobs = 0
        for card in job_cards:
            href = re.search(link, card, re.S)
            job_title = re.search(title, card, re.S)
            if callable(location):
                job_location = location(card)
            else:
                match = re.search(location, card, re.S)
                job_location = match[1] if match else None
            if not (href and job_title and job_location):
                raise ValueError("Job card schema changed")
            detail_url = urllib.parse.urljoin(detail_base or start, html.unescape(href[1]))
            parts = urllib.parse.urlsplit(detail_url)
            if (parts.scheme, parts.netloc) != detail_origin or not re.fullmatch(detail_path, parts.path):
                raise ValueError("Unexpected job detail URL")
            reference = re.search(requisition, card, re.S) if requisition else None
            if requisition and not reference:
                raise ValueError("Job card has no requisition identifier")
            job_id = strip_html(reference[1]) if reference else parts.path.rsplit("/", 1)[-1]
            if job_id in seen_jobs:
                continue
            seen_jobs.add(job_id)
            new_jobs += 1
            date = re.search(posted, card, re.S) if posted else None
            yield {"title": strip_html(job_title[1]), "location": strip_html(job_location),
                   "reqId": job_id, "postedDate": to_date(strip_html(date[1])) if date else None, "applyLink": detail_url,
                   "detail": lambda detail_url=detail_url: detail(detail_url)}
        if not new_jobs:
            raise ValueError("Listing pagination returned no new listings")
        if callable(next_page):
            next_link = next_page(url, page)
        else:
            match = re.search(next_page, page)
            next_link = match[1] if match else None
        url = urllib.parse.urljoin(start, html.unescape(next_link)) if next_link else None
        if url:
            parts = urllib.parse.urlsplit(url)
            if ((parts.scheme, parts.netloc) != (origin.scheme, origin.netloc)
                    or not re.fullmatch(listing_path, parts.path)):
                raise ValueError("Unexpected next-page URL")
            pause(PAUSE)
    if expected_total is not None and len(seen_jobs) != expected_total:
        raise ValueError(f"Listing count mismatch: {len(seen_jobs)} of {expected_total} advertised jobs")


def google_careers_detail(url):
    status, page = http(url, accept="text/html", max_bytes=4_000_000)
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}"}
    if status != 200:
        raise RuntimeError(f"Google job detail HTTP {status}")

    rid = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1].split("-", 1)[0]
    canonical = re.search(r'<meta property="og:url" content="https://careers\.google\.com/jobs/results/(\d+)"', page)
    if not canonical or canonical[1] != rid or 'id="apply-action-button"' not in page:
        raise ValueError("Google job detail does not confirm the requisition and application link")
    sections = re.findall(r"(?is)<h3[^>]*>(?:About the job|Responsibilities|Minimum qualifications:?)</h3>(.*?)</div>", page)
    description = strip_html("\n".join(sections))
    if not description:
        raise ValueError("Google job detail has no job description")
    posting = jsonld_posting(page, strict=False) or {}
    return {"officialReqId": rid, "descriptionText": description, "postedDate": to_date(posting.get("datePosted"))}


def google_careers(c):
    yield from html_job_board(
        c,
        cards=r"""(<li class="lLd3Je" ssk=['"]\d+:\d+['"][^>]*>.*?<a\b[^>]+aria-label="Learn more about [^"]+"[^>]*></a>)""",
        link=r'href="(jobs/results/\d+-[a-z0-9-]+)(?:\?[^"]*)?" aria-label="Learn more about ',
        title=r'<h3[^>]*>(.*?)</h3>',
        location=lambda card: " | ".join(dict.fromkeys(
            value.lstrip("; ") for value in re.findall(r'<span class="r0wTof(?: [^"]*)?">([^<]+)', card)
        )),
        detail_base="https://www.google.com/about/careers/applications/",
        detail_path=r"/about/careers/applications/jobs/results/\d+-[a-z0-9-]+",
        requisition=r'href="jobs/results/(\d+)-[a-z0-9-]+(?:\?[^"]*)?" aria-label="Learn more about ',
        next_page=r'href="([^"]+)" aria-label="Go to next page"',
        total_count=r'<span class="SWhIm">([\d,]+)</span>\s*jobs matched',
        detail=google_careers_detail,
    )

def teamtailor(c):
    """Collect the employer's public, location-filtered Teamtailor board."""
    yield from html_job_board(
        c,
        cards=r'(<li class="w-full">(?:(?!</li>).)*href="[^"]*/jobs/\d+-[^"]+"(?:(?!</li>).)*</li>)',
        link=r'href="([^"]*/jobs/\d+-[^"]+)"',
        title=r'<a[^>]+href="[^"]*/jobs/\d+-[^"]+"[^>]*>(.*?)</a>',
        location=r'<div class="text-md mt-4">(.*?)</div>',
        detail_path=r'/jobs/\d+-[^/]+',
        next_page=r'href="([^"]*/jobs/show_more\?[^"]+)"',
        listing_path=r'/jobs(?:/show_more)?',
        empty_marker=r'<turbo-frame id="jobs_list">(?:(?!</turbo-frame>).)*No matching jobs',
        requisition=r'href="[^"]*/jobs/(\d+)-[^"]+"',
        detail=jsonld_detail,
    )


def beiersdorf(c):
    """Read the public Mumbai search and reconcile its advertised result count."""
    yield from html_job_board(
        c,
        cards=r'(<li class="cw-job [^"]+">.*?</li>)',
        link=r'href="([^"]+)"',
        title=r'<div class="cw-job-title">(.*?)</div>',
        location=r'<span>([^<]+)</span>[ \t\r\n]*</a>',
        detail_path=r'/career/jobs/[a-f0-9]{32}',
        next_page=lambda _url, _page: None,
        total_count=r'id="result"[ \t]+data-result-count="([0-9,]+)"',
        detail=lambda url: jsonld_detail(url, strict=False),
    )


def jsonld_detail(url, *, bnp_application=False, strict=True, workday_host=None, fallback=None):
    status, page = http(url, accept="text/html")
    if status in (404, 410):
        return {"open": False, "closedReason": f"official detail HTTP {status}",
                "descriptionText": "", "postedDate": None}
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    jp = jsonld_posting(page, strict=strict)
    if jp is None and fallback:
        jp = fallback(url, page)
    if jp is None:
        if reason := closed_posting_message(page):
            return closed_detail(reason)
        raise ValueError("job detail page has no recognized posting data")
    expired = to_date(jp.get("validThrough"))
    locations = jp.get("jobLocation") or []
    locations = locations if isinstance(locations, list) else [locations]
    parts = []
    for loc in locations:
        address = loc.get("address", {}) if isinstance(loc, dict) else {}
        for item in address if isinstance(address, list) else [address]:
            if isinstance(item, dict):
                country = item.get("addressCountry")
                if isinstance(country, dict):
                    country = country.get("name")
                fields = [item.get("addressLocality"), item.get("addressRegion"), country]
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
    if workday_host:
        for href in re.findall(r'href="([^"]+)"', page):
            candidate = html.unescape(href)
            if workday_apply_url(candidate, workday_host):
                application_url = candidate
                break
    identifier = jp.get("identifier")
    requisition = identifier.get("value") if isinstance(identifier, dict) else identifier
    return {"title": jp["title"], "location": " | ".join(filter(None, parts)), "postedDate": to_date(jp.get("datePosted")),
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
    if len(rows) != snapshot["totalCount"]:
        raise RuntimeError(f"PhonePe snapshot returned {len(rows)} of {snapshot['totalCount']} advertised rows")
    if len(rows) == 1000:
        raise RuntimeError("PhonePe snapshot reached its observed 1,000-row cap; completeness is unverified")



class JioSearchForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.hidden = {}
        self.next_button = None

    def handle_starttag(self, tag, attributes):
        fields = dict(attributes)
        if tag == "form" and fields.get("id") == "Form1":
            self.action = fields.get("action")
        if tag != "input" or not fields.get("name"):
            return
        name, value = fields["name"], fields.get("value", "")
        if fields.get("type") == "hidden":
            self.hidden[name] = value
        if name.endswith("$lnkNext") and "disabled" not in fields:
            self.next_button = name, value


def jio_detail(url, title, posted):
    status, page = http(url, accept="text/html")
    if status != 200:
        raise RuntimeError(f"Jio detail HTTP {status}")
    blocks = re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page)
    for posting in extract_postings(blocks):
        match = re.fullmatch(r"(.*?)\s*\(\s*(\d+)\s*\)\s*", posting["title"])
        if match and title.casefold() in {match[1].strip().casefold(), posting["title"].strip().casefold()} and to_date(posting.get("datePosted")) == posted:
            return {"officialReqId": match[2], "postedDate": posted, "descriptionText": strip_html(posting["description"])}
    raise ValueError("Jio detail has no matching dated requisition")


def jio(c):
    url = c["career_url"]
    opener = urllib.request.build_opener(RobotsPolicy(), NoRedirect(), urllib.request.HTTPCookieProcessor())
    data = None
    seen = set()
    for number in range(1, 51):
        status, page = http(url, data, accept="text/html", timeout=20, opener=opener,
                            headers={"Content-Type": "application/x-www-form-urlencoded"} if data else None)
        if status != 200:
            raise RuntimeError(f"Jio listing HTTP {status} from {url}")
        marker = re.search(r"Showing (\d+) of (\d+) Pages", page)
        if not marker or int(marker[1]) != number:
            raise ValueError("Jio search returned an unexpected page")
        rows = re.findall(r'(?s)id="MainContent_lstJoblist_hylUser_\d+" href="([^"]+)"[^>]*>(.*?)</a>.*?lstJoblist_Label2_\d+">([^<]+).*?lstJoblist_Label1_\d+">([^<]+)', page)
        if not rows:
            raise ValueError("Jio page has no recognized job rows")
        for href, title, loc, date in rows:
            detail_url = urllib.parse.urljoin(url, html.unescape(href))
            parts = urllib.parse.urlsplit(detail_url)
            ids = urllib.parse.parse_qs(parts.query).get("jbID", [])
            title, posted = strip_html(title), to_date(date)
            reference = re.search(r"\(\s*(\d+)\s*\)$", title)
            if ((parts.scheme, parts.netloc, parts.path) != ("https", "careers.jio.com", "/frmjobdescription.aspx")
                    or len(ids) != 1 or not reference or reference[1] in seen or not posted):
                raise ValueError("Jio returned an unexpected, undated, or repeated posting")
            req_id = reference[1]
            seen.add(req_id)
            yield {"title": title, "location": strip_html(loc), "postedDate": posted, "reqId": req_id,
                   "applyLink": detail_url, "detail": lambda u=detail_url,t=title,p=posted: jio_detail(u,t,p)}
        if number == int(marker[2]):
            log(f"Jio listing pagination complete: {number} pages, {len(seen)} postings")
            return
        form = JioSearchForm()
        form.feed(page)
        target = urllib.parse.urljoin(url, form.action or "")
        parts = urllib.parse.urlsplit(target)
        if (parts.scheme, parts.netloc, parts.path) != ("https", "careers.jio.com", "/frmfuncwisejob.aspx") or not form.next_button:
            raise ValueError("Jio next-page form is missing or unexpected")
        name, value = form.next_button
        data = urllib.parse.urlencode({**form.hidden, name: value}).encode()
        url = target
        pause(PAUSE)
    raise ValueError("Jio listing exceeded page limit")


def uber(c):
    """Read the India filter on Uber's public job search."""
    origin = "https://" + c["host"]
    seen = set()
    total = None
    for page in range(1, 101):
        query = urllib.parse.urlencode({"countries": "India", "page": page})
        result = get_json(f"{origin}/api/jobs/search/?{query}")
        if total is None:
            total = result["totalJobs"]
        if result["page"] != page or result["totalJobs"] != total:
            raise ValueError("Uber listing count or page changed during collection")
        for job in result["jobs"]:
            reference = str(job["Reference"])
            date = to_date(job["DisplayDate"])
            locations = [loc for loc in job["Locations"] if loc.get("Country") == "India"]
            link = next((url["Url"] for url in job["Urls"] if url.get("IsDefault")), "")
            if reference in seen or not date or not locations or not re.fullmatch(r"/en/jobs/[0-9]+/?", link):
                raise ValueError("Uber listing returned an invalid, undated, or duplicate job")
            seen.add(reference)
            location = " | ".join(loc.get("City") or loc.get("Region") or "India" for loc in locations)
            detail = {"postedDate": date, "descriptionText": strip_html(job.get("Description") or ""), "open": True}
            yield {"title": job["Title"], "reqId": reference, "location": location, "postedDate": date,
                   "applyLink": origin + link, "detail": lambda detail=detail: detail}
        if page >= result["totalPages"]:
            if len(seen) != total:
                raise ValueError(f"Uber listing count mismatch ({len(seen)} of {total})")
            log(f"Uber listing pagination complete: {page} pages, {total} jobs")
            return
        if not result["jobs"]:
            raise ValueError("Uber listing returned an empty intermediate page")
        pause(PAUSE)
    raise ValueError("Uber listing exceeded the page limit")


def my_next_hire(c):
    origin = f"https://{c['host']}"
    rows = get_json(f"{origin}/employer/careers/reqlist/get", {"source": "careers"})["reqDetailsBOList"]
    if not isinstance(rows, list):
        raise ValueError("MyNextHire listing has no requisition array")
    ids = {row["reqId"] for row in rows}
    if len(ids) != len(rows) or any(not isinstance(job_id, int) or job_id <= 0 for job_id in ids):
        raise ValueError("MyNextHire listing has invalid or repeated requisition IDs")
    if not rows:
        return
    date_url = f"{origin}/ats/public-apis/v1/careers/job-posting-dates/list"
    dates = get_json(date_url, {"srcShortName": "careers", "requisitionIdList": sorted(ids)})
    latest = {}
    for record in dates["data"]["careersJobPostingDatesList"]:
        job_id, posted = record["requisitionId"], to_date(record["publishedOn"])
        if job_id not in ids or not posted:
            raise ValueError("MyNextHire returned an invalid publication record")
        latest[job_id] = max(latest.get(job_id, posted), posted)
    if latest.keys() != ids:
        raise ValueError(f"MyNextHire returned publication dates for {len(latest)} of {len(ids)} jobs")
    log(f"MyNextHire listing complete: {len(rows)} jobs and publication dates")
    for row in rows:
        job_id = row["reqId"]
        context = {"pageType": "jd", "cvSource": "careers", "reqId": job_id,
                   "requester": {"id": "", "code": "", "name": ""}, "page": "careers",
                   "bufilter": -1, "customFields": {}}
        encoded = base64.b64encode(json.dumps(context, separators=(",", ":")).encode()).decode()
        location = " | ".join(dict.fromkeys(filter(None, [row.get("location"),
                     *(item.get("office") for item in (row.get("locationList") or []))])))
        description = strip_html(row.get("jdDisplay"))
        yield {"title": row["reqTitle"], "location": location, "reqId": job_id,
               "postedDate": latest[job_id], "applyLink": f"{c['career_url']}?src%3Dcareers%26p%3D{encoded}",
               "detail": lambda description=description: {"descriptionText": description}}


def peoplestrong_detail(base, slug, job_code, listing_date):
    parts = "basic,organisational,descriprion,workflow,skill,qualification,certification,language,applied"
    data = get_json(f"{base}/job/{slug}/v2?part={parts}&isReqId=false")["response"]
    if not isinstance(data, dict) or data.get("requisitionCode") != job_code:
        raise ValueError("PeopleStrong detail did not match the listed requisition")
    posted = to_date(data.get("CandidatePortalStartDate"))
    if posted != listing_date:
        raise ValueError(f"PeopleStrong posting dates disagree for {job_code}: {listing_date}, {posted}")
    return {"open": data.get("requisitionStatus") == "OPEN", "postedDate": posted,
            "closingDate": to_date(data.get("CandidatePortalEndDate")),
            "descriptionText": strip_html(data.get("jobDescription"))}


class PeopleStrongPaginationChanged(ValueError):
    """The board changed size or stopped serving rows before the advertised end."""


def peoplestrong(c):
    host = c["host"]
    base = f"https://{host}{PEOPLESTRONG_API_PATH}"
    organization_unit = c.get("organization_unit")
    cutoff = c.get("_cutoff")
    offset, total = 0, None
    seen = set()
    newest_first, last_posted = True, None
    for page in range(1, 501):
        # The public list caps its response at 99 rows, including when asked for 100.
        payload = get_json(f"{base}/jobs/v1?offset={offset}&limit=100", {})
        count, rows = payload.get("totalRecords"), payload.get("response")
        if count == 0 and rows is None and (payload.get("messageCode") or {}).get("code") == 200:
            rows = []
        if not isinstance(count, int) or count < 0 or not isinstance(rows, list):
            raise ValueError("PeopleStrong listing has no valid count or results array")
        if total is None:
            total = count
        if total != count:
            raise PeopleStrongPaginationChanged(f"PeopleStrong total changed from {total} to {count} at offset {offset}")
        if offset + len(rows) > total or (not rows and offset < total):
            raise PeopleStrongPaginationChanged(f"PeopleStrong returned {len(rows)} rows at offset {offset} of {total}")
        for row in rows:
            code, url = row["jobCode"], row["jobDetailUrl"]
            parts = urllib.parse.urlsplit(url)
            match = re.fullmatch(r"/job/detail/([A-Za-z0-9_-]+)", parts.path)
            if parts.scheme != "https" or parts.netloc != host or not match:
                raise ValueError("PeopleStrong returned an unexpected job detail URL")
            if not code or code in seen:
                raise ValueError(f"PeopleStrong returned a missing or repeated requisition: {code}")
            seen.add(code)
            if organization_unit:
                units = (row.get("organizationUnitComplete") or "").split(">")
                if organization_unit not in units:
                    continue
            posted = to_date(row.get("jobPostedDate"))
            if not posted:
                raise ValueError(f"PeopleStrong listing has no posting date for {code}")
            if last_posted is not None and posted > last_posted:
                newest_first = False  # the order is not by posting date, so every page must be read
            last_posted = posted
            location = row.get("locationHierarchyComplete") or row.get("locationHierarchy") or ""
            yield {"title": row["jobTitle"], "location": location.replace(">", ", "), "reqId": code,
                   "postedDate": posted, "applyLink": url, "closingDate": to_date(row.get("jobClosureDate")),
                   "detail": lambda slug=match[1], code=code, posted=posted: peoplestrong_detail(base, slug, code, posted)}
        offset += len(rows)
        if offset == total:
            log(f"PeopleStrong listing pagination complete: {page} pages, {total} jobs")
            return
        # Large boards (Bajaj Finance has ~12,500 rows) list newest first. Once every row read so far has been in
        # posting-date order and the last one is older than the collection window, later pages can only be older.
        if cutoff and newest_first and last_posted is not None and last_posted < cutoff:
            log(f"PeopleStrong listing reached postings older than {cutoff} after {page} pages "
                f"({offset} of {total} jobs); the rest are older")
            return
        if not is_peoplestrong_host(host):
            pause(PAUSE)
    raise ValueError("PeopleStrong listing exceeded its page limit")


def skima(c):
    origin = f"https://{c['host']}"
    status, page = http(f"{origin}/", accept="text/html")
    if status != 200:
        raise RuntimeError(f"Skima careers HTTP {status}")
    status, sitemap = http(f"{origin}/sitemap.xml", accept="application/xml")
    if status != 200:
        raise RuntimeError(f"Skima sitemap HTTP {status}")
    tree = ElementTree.fromstring(sitemap)
    if tree.tag != "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset":
        raise ValueError("Skima sitemap is not a URL inventory")
    job_path = re.compile(r"/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)
    paths = set()
    for entry in tree.findall("./{*}url/{*}loc"):
        parts = urllib.parse.urlsplit(entry.text or "")
        if parts.scheme != "https" or parts.netloc != c["host"]:
            raise ValueError("Skima sitemap returned a different host")
        if job_path.fullmatch(parts.path):
            paths.add(parts.path)
    visible = set()
    for href in re.findall(r'<a\b[^>]*\bhref="([^"]+)"', page, re.I):
        parts = urllib.parse.urlsplit(urllib.parse.urljoin(origin, html.unescape(href)))
        if parts.scheme == "https" and parts.netloc == c["host"] and job_path.fullmatch(parts.path):
            visible.add(parts.path)
    empty = "Currently there are no job postings available." in page
    if visible != paths or empty != (not paths):
        raise ValueError("Skima careers page and sitemap inventories disagree")
    log(f"Skima careers page and sitemap agree: {len(paths)} jobs")
    for path in sorted(paths):
        url = origin + path
        status, detail_page = http(url, accept="text/html")
        if status != 200:
            raise RuntimeError(f"Skima detail HTTP {status}")
        if "This job posting is no longer accepting applications" in detail_page:
            continue
        job = jsonld_posting(detail_page)
        if not job or not to_date(job.get("datePosted")):
            raise ValueError("Skima detail has no dated JobPosting")
        locations = job.get("jobLocation") or []
        if isinstance(locations, dict):
            locations = [locations]
        places = [place.get("address", {}).get("addressLocality") for place in locations]
        yield {"title": job["title"], "location": " | ".join(filter(None, places)), "reqId": path[1:],
               "postedDate": to_date(job["datePosted"]), "applyLink": url,
               "detail": lambda job=job: {"descriptionText": strip_html(job.get("description")),
                                          "closingDate": to_date(job.get("validThrough"))}}
        pause(PAUSE)


def zwayam_search(c, offset, branches, *, facet="Branch"):
    filters = {"paginationStartNo": offset, "selectedCall": "sort", "anyOfTheseWords": "",
               "sortCriteria": {"name": "modifiedDate", "isAscending": False}}
    if branches:
        filters["facetSelectionString"] = {facet: branches}
    fields = {"filterCri": json.dumps(filters), "domain": c["host"],
              "companyId": base64.b64encode(c["company_id"].encode()).decode()}
    boundary = uuid.uuid4().hex
    body = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                   for key, value in fields.items()) + f"--{boundary}--\r\n"
    payload = get_json(f"https://{c['api_host']}/jobs/search", body.encode(), timeout=25,
                       headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    if payload.get("code") != 200 or not isinstance(payload.get("data"), dict):
        raise ValueError("Zwayam search has no verified inventory")
    return payload["data"]


def zwayam_detail(c, job_id, slug, reference, *, require_date=True):
    pause(PAUSE)
    detail = get_json(f"https://{c['api_host']}/jobs-service/v1/jobs/careersite",
                      {"jobUrl": slug, "jobId": str(job_id), "externalSource": "CareerSite",
                       "campusUrl": "empty", "companyId": c["company_id"]})
    if detail.get("id") != job_id or (reference is not None and str(detail.get("referenceNumber")) != reference):
        raise ValueError("Zwayam job detail does not match the listing")
    fields = detail.get("jobConfigurationData") or {}
    posted = to_date(str(fields.get("Posted On", "")).replace("-", " "))
    if require_date and not posted:
        raise ValueError("Zwayam detail does not have a parseable Posted On date")
    status = detail.get("status")
    if type(status) is not int:
        raise ValueError("Zwayam detail has an unknown posting status")
    if status != 1:
        return closed_detail("official Zwayam detail is inactive")
    return {"postedDate": posted, "descriptionText": strip_html(fields.get("Job Description") or fields.get("Description") or ""),
            "open": True}


def zwayam(c):
    inventory = zwayam_search(c, 0, [])
    branch_counts = inventory["facets"]["Branch"]
    if sum(bucket["doc_count"] for bucket in branch_counts) != inventory["totalCount"]:
        raise ValueError("Zwayam branch inventory does not reconcile")
    scoped = {bucket["key"]: bucket["doc_count"] for bucket in branch_counts
              if re.search(c["branch_pattern"], bucket["key"], re.I)}
    expected = sum(scoped.values())
    if not expected:
        raise ValueError("Zwayam has no verified branch scope")
    cutoff = c.get("_cutoff")
    observed, references = set(), set()
    offset = page_number = 0
    # The search is sorted by modifiedDate, newest first. A posting cannot be published after its last change,
    # so once rows are older than the window (and the order has held on every row) later pages can only be older.
    dated, newest_first, last_modified = True, True, None
    while offset < expected:
        pause(PAUSE)
        page_number += 1
        page_started = time.monotonic()
        page = zwayam_search(c, offset, list(scoped))
        rows = page["data"]
        log(f"{c.get('name', 'Zwayam')}: Zwayam page {page_number} at offset {offset}: {len(rows or [])} rows in "
            f"{time.monotonic() - page_started:.1f}s")
        if page["totalCount"] != expected or not rows or offset + len(rows) > expected:
            raise ValueError(f"Zwayam did not reconcile the inventory at offset {offset}")
        for hit in rows:
            row = hit["_source"]
            job_id, branch, slug, reference = row["id"], row["text6"], row["jobUrl"], str(row["referenceNumber"])
            modified = zwayam_modified(row.get("modifiedDate"))
            if modified is None:
                dated = False
            else:
                if last_modified is not None and modified > last_modified:
                    newest_first = False
                last_modified = modified
            if job_id in observed or reference in references:
                raise ValueError(f"Zwayam repeated posting {reference} at offset {offset}")
            if (branch not in scoped or not re.fullmatch(r"[a-z0-9_-]+", reference, re.I)
                    or not re.fullmatch(r"[a-z0-9_-]+", slug, re.I)):
                raise ValueError(f"Zwayam returned an invalid or out-of-scope posting at offset {offset}")
            observed.add(job_id)
            references.add(reference)
            yield {"title": row["jobTitle"], "location": branch, "reqId": reference, "postedDate": None,
                   # The last change bounds the posting date, so an older row needs no detail request.
                   **({"postedHint": modified} if modified and dated and newest_first else {}),
                   "listingDated": dated and newest_first,
                   "applyLink": f"{c['career_url']}/jobview/{slug}?id={job_id}",
                   "detail": lambda j=job_id, s=slug, r=reference: zwayam_detail(c, j, s, r)}
        offset += len(rows)
        if bool(page["hasMoreData"]) != (offset < expected):
            raise ValueError(f"Zwayam continuation disagrees with inventory at offset {offset}")
        if cutoff and dated and newest_first and last_modified is not None and last_modified < cutoff and offset < expected:
            log(f"{c.get('name', 'Zwayam')}: Zwayam listing reached postings last changed before {cutoff} after {page_number} pages "
                f"({offset} of {expected} jobs); the rest are older")
            return
    log(f"Zwayam branch pagination complete: {len(scoped)} branches, {offset}/{expected} jobs")


def zwayam_modified(value):
    """The date of a Zwayam row's modifiedDate (epoch seconds or milliseconds, or a date string), or None."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    return to_date(str(value))


def zwayam_location(c):
    """Read a Zwayam inventory whose location facet permits overlapping cities."""
    inventory = zwayam_search(c, 0, [])
    branches = [bucket["key"] for bucket in inventory["facets"]["Location"]
                if bucket["doc_count"] and location_ok(bucket["key"])]
    if not branches:
        return
    seen = set()
    expected = None
    while expected is None or len(seen) < expected:
        offset = len(seen)
        page = zwayam_search(c, offset, branches, facet="Location")
        total, rows = page["totalCount"], page["data"]
        if (not isinstance(total, int) or total < 0 or (expected is not None and total != expected)
                or offset + len(rows) > total or (not rows and offset < total)):
            raise ValueError("Zwayam location inventory count does not match pagination")
        expected = total
        for hit in rows:
            row = hit["_source"]
            job_id, slug = row["id"], row["jobUrl"]
            if (not isinstance(job_id, int) or job_id in seen
                    or not re.fullmatch(r"[a-z0-9_-]+", slug, re.I)):
                raise ValueError("Zwayam location inventory has an invalid or repeated posting")
            seen.add(job_id)
            if row.get("status") != 1 or row.get("displayStatus") != "Open":
                continue
            description = strip_html(row.get("longDescription") or row.get("shortDescription"))
            yield {"title": row["jobTitle"], "location": row["location"], "reqId": str(job_id),
                   "postedDate": None, "applyLink": f"{c['career_url']}/jobview/{slug}?id={job_id}",
                   "detailInline": True, "detail": lambda description=description: {"descriptionText": description}}
        if bool(page["hasMoreData"]) != (len(seen) < expected):
            raise ValueError("Zwayam location inventory continuation does not match pagination")
        if len(seen) < expected:
            pause(PAUSE)



crisil = zwayam_location

def workday_apply_url(url, host):
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme, parts.netloc) == ("https", host) and not (parts.query or parts.fragment) and bool(
        re.fullmatch(r"/[^/]+(?:/[^/]+)?/job/(?:[^/]+/)*[^/]+/apply", parts.path)
    )


def structured_search_board(c):
    """Read filtered jobs and requisition IDs from a public board's server-rendered state."""
    url = c["career_url"]
    host = c["host"]
    status, page = http(url, accept="text/html")
    if status != 200:
        raise RuntimeError(f"Job board HTTP {status} from {url}")
    state = re.search(r"window\.__PRELOAD_STATE__\s*=\s*", page)
    if state is None:
        raise ValueError("Missing structured job inventory")
    data, _ = json.JSONDecoder().raw_decode(page, state.end())
    search = data["jobSearch"]
    jobs, total = search["jobs"], search["totalJob"]
    if not isinstance(jobs, list) or type(total) is not int or total < len(jobs):
        raise ValueError("Invalid structured job inventory count")
    seen = set()
    for row in jobs:
        rid, title = row["requisitionID"], row["title"]
        detail_url = urllib.parse.urljoin(url, row["originalURL"])
        application = row["applyURL"]
        parts = urllib.parse.urlsplit(detail_url)
        if (not re.fullmatch(r"[a-z0-9_-]+", rid, re.I) or rid in seen or not title
                or (parts.scheme, parts.netloc) != ("https", host)
                or not re.fullmatch(r"/[^/]+/job/[a-z0-9_-]+", parts.path, re.I)
                or not workday_apply_url(application, c["workday_host"])
                or not urllib.parse.urlsplit(application).path.endswith(f"_{rid}/apply")):
            raise ValueError("Structured job inventory contains an invalid or duplicate record")
        seen.add(rid)
        location = " | ".join(loc["locationText"] for loc in row["locations"] if loc.get("locationText"))
        posted = next((to_date(field.get("value")) for field in row.get("jobCardExtraFields", [])
                       if field.get("attribute_name") == "cf_posting_start"), None)

        def detail(detail_url=detail_url, application=application, rid=rid, posted=posted, location=location):
            result = jsonld_detail(detail_url)
            if result["open"]:
                result.update(officialReqId=rid, officialApplicationUrl=application,
                              postedDate=posted or result["postedDate"], location=location or result["location"])
            return result

        yield {"title": title, "location": location, "reqId": rid, "postedDate": posted,
               "applyLink": application.removesuffix("/apply"), "detail": detail}
    if len(jobs) != total:
        raise ValueError(f"Structured job board exposes {len(jobs)} of {total} records in its initial page")


def kantar_careers(c):
    """Read Kantar's complete public careers inventory independently of Workday."""
    origin = f"https://{c['host']}"
    data = get_json(f"{origin}/api/careers/GetJobs?pageSize=100", max_bytes=4_000_000)
    rows, total, pager = data["Report_Entry"], data["TotalJobs"], data["Pager"]
    if (not isinstance(rows, list) or type(total) is not int or total != len(rows)
            or pager["TotalItems"] != total or pager["CurrentPage"] != 1
            or pager["TotalPages"] > 1):
        raise ValueError("Kantar careers inventory does not match the advertised count")
    seen = set()
    for row in rows:
        reference = re.match(r"^(R[0-9]+)\b", row["Job_Req_ID"])
        if reference is None or reference[1] in seen:
            raise ValueError("Kantar careers inventory contains an invalid or duplicate requisition")
        rid = reference[1]
        seen.add(rid)
        if row["Country"] != "India" or not location_ok(row["Primary_Location"]):
            continue
        application = row["externalApplyURL"]
        parsed = urllib.parse.urlsplit(application)
        if (not workday_apply_url(application, c["workday_host"])
                or not parsed.path.startswith("/KANTAR/job/")
                or not parsed.path.endswith(f"_{rid}/apply")):
            raise ValueError("Kantar application URL does not match the requisition")
        description = strip_html(row["Additional_Job_Description"])
        if not row["Job_Post_Title"].strip() or not description:
            raise ValueError("Kantar listing does not supply a title and description")

        def detail(rid=rid, application=application, description=description):
            status, page = http(f"{origin}/job-description?referenceID={rid}", accept="text/html")
            if status in (404, 410):
                return {"open": False, "closedReason": f"official detail HTTP {status}"}
            if status != 200:
                raise RuntimeError(f"Kantar detail HTTP {status}")
            ref = re.search(r"Ref:\s*</span>\s*<span[^>]*>\s*(R[0-9]+)\s*</span>", page)
            links = re.findall(r'href="([^"]+)"', page)
            if not ref or ref[1] != rid or application not in map(html.unescape, links):
                raise ValueError("Kantar detail does not corroborate the listed application")
            return {"descriptionText": description, "officialReqId": rid, "officialApplicationUrl": application}

        # The careers report's Start_Date is distinct from the Workday publication date.
        yield {"title": row["Job_Post_Title"], "location": row["Primary_Location"], "reqId": rid,
               "postedDate": None, "applyLink": application.removesuffix("/apply"), "detail": detail}


def bookmyshow_detail(url, slug, description):
    detail = jsonld_detail(url, strict=False)
    if detail["open"]:
        if detail.get("officialReqId") != slug:
            raise ValueError("BookMyShow detail does not match the listed application")
        detail["descriptionText"] = description
        # The listing supplies the location and omits missing address fields.
        detail.pop("location", None)
    return detail


def bookmyshow(c):
    """Collect the published jobs returned by the official careers page's API."""
    data = get_json(f"https://{c['host']}/pwa/api/careers/job-listing", max_bytes=2_000_000)
    meta, rows = data["meta"], data["objects"]
    if (not isinstance(rows, list) or meta["offset"] != 0 or type(meta["total"]) is not int
            or meta["total"] != len(rows) or len(rows) > meta["limit"]):
        raise ValueError("BookMyShow did not return its complete advertised inventory")

    jobs, seen, links = [], set(), set()
    for row in rows:
        rid = row["id"]
        if type(rid) is not int or rid <= 0 or rid in seen:
            raise ValueError("BookMyShow returned an invalid or repeated requisition ID")
        seen.add(rid)
        # Match the public site's exclusion of postings tagged Offline.
        if row["state"] != "Published" or row["is_private"] or row["is_archived"] or "Offline" in row["tags"]:
            continue
        url = urllib.parse.urlsplit(row["hosted_url"])
        match = re.fullmatch(r"/jobs/([a-z0-9]+)/", url.path)
        if ((url.scheme, url.netloc) != ("https", c["application_host"]) or not match
                or url.query or url.fragment or url.geturl() in links):
            raise ValueError("BookMyShow returned an invalid or repeated applicant tracking link")
        links.add(url.geturl())
        address = row["location"]
        location = ", ".join(address[field] for field in ("city", "state", "country") if address.get(field))
        description = strip_html(row["description"])
        if not row["title"].strip() or not location or not description:
            raise ValueError("BookMyShow returned a listing without a title, location or description")
        jobs.append({"title": row["title"], "location": location, "reqId": rid, "applyLink": url.geturl(),
                     "postedDate": None, "closingDate": to_date(row.get("close_date")),
                     "detail": lambda url=url.geturl(), slug=match[1], description=description:
                         bookmyshow_detail(url, slug, description)})
    yield from jobs


def upstox(c):
    """Read the current public openings embedded in the official careers page."""
    status, page = http(c["career_url"], accept="text/html", max_bytes=2_000_000)
    if status != 200:
        raise RuntimeError(f"Upstox careers HTTP {status}")
    state = next_flight_state(page)
    inventories = list(re.finditer(r'"initialJobs":\s*', state))
    if len(inventories) != 1:
        raise ValueError("Upstox careers has no unique embedded job inventory")
    rows, _ = json.JSONDecoder().raw_decode(state, inventories[0].end())
    if not isinstance(rows, list) or not rows:
        raise ValueError("Upstox careers has no openings and no verified empty-board signal")

    jobs = {}
    for row in rows:
        rid, title, location, description = (row[key] for key in ("id", "title", "location", "description"))
        if (not re.fullmatch(r"[a-f0-9]{14}", rid) or rid in jobs or row.get("isActive") is not True
                or not title.strip() or not location.strip() or not strip_html(description)):
            raise ValueError("Upstox careers returned an invalid or repeated opening")
        path = f"/ms/candidatev2/main/careers/jobDetails/{rid}?from=all"
        link = f"https://{c['application_host']}{path}"
        # The page's postedDate is derived from record creation, not publication.
        jobs[rid] = {"title": title, "location": location, "reqId": rid, "applyLink": link, "postedDate": None,
                     "detailInline": True, "detail": lambda description=description: {
                         "descriptionText": strip_html(description),
                     }}
    yield from jobs.values()


def nse_careers(c):
    """Check the official vacancy notice and surface changes to the board."""
    status, page = http(c["career_url"], accept="text/html", max_bytes=1_000_000)
    if status != 200:
        raise RuntimeError(f"NSE careers HTTP {status}")
    message = "At the moment, we do not have any active vacancies."
    if any(line.strip().startswith(message) for line in strip_html(page).splitlines()):
        return ()
    raise ValueError("NSE careers vacancy notice changed; review the official listing format")


def paginated_structured_board(c):
    """Read a country-filtered inventory from the employer's own Paradox careers site."""
    start = urllib.parse.urlsplit(c["career_url"])
    seen = set()
    expected = None
    for number in range(1, 101):
        path = start.path if number == 1 else f"{start.path}/page/{number}"
        url = start._replace(path=path).geturl()
        status, page = http(url, accept="text/html")
        if status != 200:
            raise RuntimeError(f"Job board HTTP {status} from {url}")
        marker = re.search(r"window\.__PRELOAD_STATE__\s*=\s*", page)
        if marker is None:
            raise ValueError("Missing structured job inventory")
        state, _ = json.JSONDecoder().raw_decode(page, marker.end())
        search = state["jobSearch"]
        if (search["params"].get("page_number", 1) != number
                or search["params"].get("filter", {}).get("country") != ["India"]):
            raise ValueError("Job board returned an unexpected page or country")
        total = search["totalJob"]
        if type(total) is not int or total < 0 or (expected is not None and total != expected):
            raise ValueError("Job board inventory count changed during pagination")
        expected = total
        jobs = search["jobs"]
        if not isinstance(jobs, list) or (not jobs and len(seen) < expected):
            raise ValueError("Job board inventory ended early")
        for row in jobs:
            rid = row["requisitionID"]
            detail_url = urllib.parse.urljoin(c["career_url"], row["originalURL"])
            detail_path = urllib.parse.urlsplit(detail_url)
            application = row["applyURL"]
            parts = urllib.parse.urlsplit(application)
            if (not re.fullmatch(r"[a-z0-9_-]+", rid, re.I) or rid in seen or not row["title"]
                    or (detail_path.scheme, detail_path.netloc) != (start.scheme, start.netloc)
                    or not re.fullmatch(r"/[^/]+/job/[a-f0-9]{32}", detail_path.path, re.I)
                    or not workday_apply_url(application + "/apply", c["workday_host"])
                    or not re.search(r"_" + re.escape(rid) + r"(?:-\d+)?$", parts.path)):
                raise ValueError("Job board inventory contains an invalid or repeated requisition")
            seen.add(rid)
            location = " | ".join(loc["locationText"] for loc in row["locations"] if loc.get("locationText"))

            def detail(detail_url=detail_url, application=application, rid=rid):
                result = jsonld_detail(detail_url)
                if result["open"]:
                    if result.get("officialReqId") != rid or not result["postedDate"] or not result["descriptionText"]:
                        raise ValueError("Job detail has no matching requisition, date or description")
                    result["officialApplicationUrl"] = application
                return result

            yield {"title": row["title"], "location": location, "reqId": rid, "postedDate": None,
                   "applyLink": application, "detail": detail}
        if len(seen) == expected:
            return
        if len(seen) > expected:
            raise ValueError("Job board returned more listings than advertised")
        pause(PAUSE)
    raise ValueError("Job board exceeded its page limit")


def novo_nordisk(c):
    """Read the official India inventory using the locale set by the employer's results page."""
    origin = "https://" + c["host"]
    query = urllib.parse.urlencode({"keyword": "", "country": "India", "category": "", "locale": "en"})
    status, body = http(f"{origin}/bin/nncorp/careersearch?{query}", max_bytes=2_000_000)
    if status != 200:
        raise RuntimeError(f"Novo Nordisk careers API HTTP {status}")
    payload = json.loads(body)
    data = payload.get("data")
    if payload.get("status") != 200 or not isinstance(data, dict) or data.get("countriesParam") != ["India"]:
        raise ValueError("Invalid Novo Nordisk India inventory response")
    jobs, count = data.get("jobs"), data.get("totalMatches")
    if not isinstance(jobs, list) or type(count) is not int or count != len(jobs):
        raise ValueError("Novo Nordisk inventory does not match its advertised count")

    roles = {}
    for row in jobs:
        job_id = row["jobId"]
        title = row["jobTitle"].strip()
        location = row["jobLocationLabel"].strip()
        identity = re.fullmatch(r"([0-9]+)\.[a-z]{2}_[A-Z]{2}", job_id)
        if (not identity or not title or not location or row["jobCountry"].get("value") != "India"):
            raise ValueError("Invalid Novo Nordisk requisition")
        req_id = identity[1]
        role = job_id, title, location
        if req_id in roles and roles[req_id] != role:
            raise ValueError("Conflicting Novo Nordisk requisition")
        roles[req_id] = role

    for req_id, (job_id, title, location) in roles.items():
        url = f"{origin}/careers/find-a-job/job-ad.{job_id}.html"
        yield {"title": title, "location": location, "reqId": req_id, "applyLink": url,
               "postedDate": None, "detail": lambda url=url, req_id=req_id: novo_nordisk_detail(url, req_id)}


def novo_nordisk_detail(url, req_id):
    status, page = http(url, accept="text/html", max_bytes=2_000_000)
    if status != 200:
        raise RuntimeError(f"Novo Nordisk detail HTTP {status}")
    location = re.search(r"(?is)<p>\s*<b>Location</b>\s*</p>\s*<p>(.*?)</p>", page)
    description = re.search(r'(?is)<div class="job-display-details [^"]*"[^>]*>(.*?)'
                            r'<div class="job-display-details-buttons', page)
    applications = re.findall(r'(?is)<a\b[^>]*href="([^"]+)"[^>]*>\s*'
                              r'<button\b[^>]*aria-label="Apply now"', page)
    if not location or not description or not strip_html(description[1]):
        raise ValueError("Novo Nordisk detail has no location or job description")
    for href in applications:
        parts = urllib.parse.urlsplit(html.unescape(href))
        query = urllib.parse.parse_qs(parts.query)
        if (parts.scheme, parts.netloc, parts.path) == ("https", "career2.successfactors.eu", "/career") and (
            query.get("career_ns") == ["job_listing"] and query.get("company") == ["novonordisk"]
            and query.get("career_job_req_id") == [req_id] and not parts.fragment
        ):
            posting = jsonld_posting(page, strict=False) or {}
            return {"location": strip_html(location[1]), "descriptionText": strip_html(description[1]),
                    "officialReqId": req_id, "postedDate": to_date(posting.get("datePosted")),
                    "closingDate": to_date(posting.get("validThrough")), "open": True}
    raise ValueError("Novo Nordisk detail has no matching official application link")


def sitemap_jsonld(c):
    """Read a reviewed job sitemap with bounded traversal and independently checked detail URLs."""
    host = c["host"]
    scope = re.compile(c["job_path"])
    index_scope = re.compile(c.get("sitemap_path", r"/[^?#]+\.xml"))
    pending = [c["sitemap_url"]]
    visited, jobs = set(), set()
    while pending:
        url = pending.pop()
        if url in visited:
            continue
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme, parts.netloc) != ("https", host) or parts.fragment or not index_scope.fullmatch(parts.path):
            raise ValueError("Unexpected sitemap URL")
        if len(visited) >= 12:
            raise ValueError("Sitemap index exceeds the supported traversal limit")
        visited.add(url)
        status, body = http(url, accept="application/xml,text/xml", max_bytes=5_000_000)
        if status != 200:
            raise RuntimeError(f"Sitemap HTTP {status} from {url}")
        kind, links = sitemap_links(body)
        if kind == "sitemapindex":
            pending.extend(link for link in reversed(links)
                           if (p := urllib.parse.urlsplit(link)).netloc == host and index_scope.fullmatch(p.path))
        else:
            jobs.update(link for link in links if (p := urllib.parse.urlsplit(link)).scheme == "https"
                        and p.netloc == host and not p.fragment and scope.fullmatch(p.path))
    if len(jobs) > 250:
        raise ValueError("Job sitemap exceeds the supported detail limit; configure a narrower official inventory")
    if not jobs:
        return
    seen_ids = set()
    errors = []
    for url in sorted(jobs):
        try:
            detail = jsonld_detail(url)
            if not detail["open"]:
                continue
            rid = detail.get("officialReqId")
            if not rid or not detail.get("location") or not detail.get("descriptionText"):
                raise ValueError("JobPosting lacks a requisition ID, location or description")
            rid = str(rid)
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            yield {"title": detail["title"], "reqId": rid, "location": detail["location"],
                   "postedDate": detail["postedDate"], "applyLink": url, "detailInline": True,
                   "detail": lambda detail=detail: detail}
        except RobotsPathExcluded as error:
            errors.append(str(error))
        except (OSError, ValueError, RuntimeError) as error:
            if is_source_restriction(error):
                raise
            errors.append(f"{url}: {error}")
        pause(PAUSE)
    if errors:
        raise ValueError(f"{len(errors)} sitemap detail pages unavailable; first: {errors[0]}")


ADAPTERS = {"teamtailor": teamtailor, "beiersdorf": beiersdorf, "uber": uber, "jio": jio, "workday": workday, "oracle": oracle, "eightfold": eightfold, "smartrecruiters": smartrecruiters,
            "lever": lever, "greenhouse": greenhouse, "ashby": ashby, "amazon": amazon, "sf_rss": sf_rss, "radancy": radancy,
            "paradox": paradox, "icims": icims, "bofa": bofa, "phenom": phenom, "avature": avature, "jibe": jibe,
            "phonepe": phonepe, "bnp_paribas": bnp_paribas, "natwest": natwest,
            "citi_mumbai": citi_mumbai, "novartis": novartis, "equifax": equifax, "wtw": wtw, "atlassian": atlassian, "npci": npci, "servicenow": servicenow, "crisil": crisil, "hdfc_life": hdfc_life, "sitemap_jsonld": sitemap_jsonld, "structured_search": structured_search_board, "paginated_structured": paginated_structured_board, "employer_xml_feed": employer_xml_feed,
            "my_next_hire": my_next_hire, "peoplestrong": peoplestrong, "skima": skima, "zwayam": zwayam,
            "novo_nordisk": novo_nordisk, "nse_careers": nse_careers,
            "upstox": upstox, "bookmyshow": bookmyshow, "zwayam_location": zwayam_location,
            "kantar_careers": kantar_careers,
            "google_careers": google_careers}

# These adapters use a shared URL regardless of the company slug.
SHARED_HOSTS = {**public_boards.HOSTS, "amazon": "www.amazon.jobs"}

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


QUICK_STALE_HOURS = float(os.getenv("COLLECT_QUICK_STALE_HOURS", "6"))
QUICK_BLOCKED_STREAK = int(os.getenv("COLLECT_QUICK_BLOCKED_STREAK", "2"))


def select_quick(companies, previous, now=None, stale_hours=None, blocked_streak=None):
    """Choose the sources a quick refresh re-checks.

    A source is re-checked when its last state was not ``ok``, when it was last collected more than
    ``stale_hours`` ago (or never), or when it is new. Sources in a paced group (Workday) that were blocked in
    each of the last ``blocked_streak`` runs are left for the full run, because retrying them
    immediately only spends the shared challenge budget. Returns (selected, left_for_full_run)."""
    stale_hours = QUICK_STALE_HOURS if stale_hours is None else stale_hours
    blocked_streak = QUICK_BLOCKED_STREAK if blocked_streak is None else blocked_streak
    now = now or dt.datetime.now(dt.timezone.utc)
    selected, left = [], []
    for c in companies:
        prev = (previous or {}).get(c["name"])
        kind = c.get("type")
        if kind not in ADAPTERS or c.get("enabled", True) is False or not prev:
            selected.append(c)  # unconfigured/disabled entries only record their state; new sources run
            continue
        host = (c.get("api_host") or SHARED_HOSTS.get(kind) or c.get("host") or kind).lower().rstrip(".")
        paced = rate_group(host)[1] > 0
        if paced and prev.get("state") == "blocked" and (prev.get("blocked_streak") or 0) >= blocked_streak:
            left.append(c)
            continue
        stale = True
        try:
            checked = dt.datetime.fromisoformat(prev["checked_at"])
            stale = (now - checked).total_seconds() > stale_hours * 3600
        except (KeyError, TypeError, ValueError):
            pass
        if prev.get("state") != "ok" or stale:
            selected.append(c)
        else:
            left.append(c)
    return selected, left


# ---------------------------------------------------------------- collect
def collect_company(c, cutoff, status, roles):
    detail_blocked = None
    listing_date_authoritative = c.get("listing_date_authoritative", False)
    details_are_paced = c["type"] == "peoplestrong" and is_peoplestrong_host(c.get("host"))
    for stub in ADAPTERS[c["type"]]({**c, "_cutoff": cutoff}):
        remaining()
        status["listed"] += 1
        if "listingDated" in stub:
            # False as soon as any row lacks a usable listing date; the next run reads the full list daily instead.
            status["listing_dated"] = status.get("listing_dated", True) and bool(stub.pop("listingDated"))
        stub["location"] = clean_location(stub["location"])
        if not location_ok(stub["location"]) and not (c.get("detail_location") or stub.get("needsDetailLocation")):
            continue
        status["in_cities"] += 1
        # Collection is deliberately broader than recommendation. The profile matcher
        # needs the responsibilities before it can judge an unfamiliar role title.
        listing_date = stub["postedDate"]
        if listing_date_authoritative and not listing_date:
            raise ValueError(f"Official listing has no posting date for {stub['reqId']}")
        if listing_date and listing_date < cutoff:
            continue
        if not listing_date_authoritative and stub.get("postedHint") and stub["postedHint"] < cutoff:
            continue  # the listing already shows the posting is older than the window
        cached = None if c["type"] in {"ashby", "lever", "greenhouse"} else known_detail(
            c["name"], stub["reqId"], c["type"], stub["applyLink"]
        )
        if cached and c["type"] == "peoplestrong" and cached.get("postedDate") != listing_date:
            cached = None  # The detail must agree with the official posting date in this snapshot.
        try:
            if cached:
                det = cached
                status["detail_cached"] = status.get("detail_cached", 0) + 1
            elif detail_blocked:
                raise detail_blocked
            else:
                det = stub["detail"]()
                det.setdefault("detailCheckedAt", _utcnow().isoformat(timespec="seconds"))
                key = f"{c['name']}|{stub['reqId']}".lower()
                if (det.get("open", True) and det.get("descriptionText") and not det.get("closedReason")
                        and not det.get("detailPending")):
                    KNOWN_DETAILS[key] = {
                        **{field: det[field] for field in KNOWN_DETAIL_FIELDS if det.get(field)},
                        "detailCheckedAt": det["detailCheckedAt"],
                        "source": c["type"], "applyLink": stub["applyLink"],
                    }
                else:
                    KNOWN_DETAILS.pop(key, None)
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
        posted = listing_date if listing_date_authoritative else (
            det.get("postedDate") or listing_date
        )
        closed = det.get("closedReason")
        description = det.get("descriptionText", "")
        if not closed and description and len(description) <= 360:
            closed = closed_posting_message(description)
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
        location = clean_location(det.get("location")) or stub["location"]
        if not location_ok(location):
            continue
        closing = det.get("closingDate") or stub.get("closingDate") or closing_from_description(det.get("descriptionText", ""))
        if closing and closing < today():
            continue
        status["kept"] += 1
        roles.append({"company": c["name"], "target": bool(c.get("target")), "title": stub["title"].strip(),
                      "location": location, "city": "Mumbai", "postedDate": posted, "closingDate": closing,
                      "reqId": str(stub["reqId"]), "applyLink": stub["applyLink"],
                      **({"officialReqId": str(det["officialReqId"])} if det.get("officialReqId") else {}),
                      **({"officialApplicationUrl": det["officialApplicationUrl"]} if det.get("officialApplicationUrl") else {}),
                      "descriptionText": det.get("descriptionText", ""), "source": c["type"],
                      **({"postingDateUnknown": True} if not posted else {}),
                      **({"detailCheckedAt": det["detailCheckedAt"]} if det.get("detailCheckedAt") and det.get("descriptionText") else {}),
                      **({"detailPending": True} if det.get("detailPending") or not det.get("descriptionText") else {})})
        if not details_are_paced and not cached and not stub.get("detailInline"):
            pause(PAUSE / 2)
    status["listing_complete"] = True


def source_host(c):
    return (c.get("api_host") or SHARED_HOSTS.get(c["type"]) or c.get("host") or c["type"]).lower().rstrip(".")


def is_source_restriction(error):
    if isinstance(error, Blocked):
        return True
    return isinstance(error, RuntimeError) and bool(re.search(r"\bHTTP (?:401|403|429|451)\b", str(error)))


def collect_with_fallback(c, cutoff, status, roles):
    initial_status = status.copy()
    first_role_index = len(roles)
    try:
        collect_company(c, cutoff, status, roles)
        return
    except PeopleStrongPaginationChanged as first_error:
        # Restart from page one. Mixing pages from two versions of a live board
        # can both lose new requisitions and duplicate ones that moved.
        status["pagination_retry"] = str(first_error)
        remaining()
        trial = {**initial_status, "pagination_retry": str(first_error)}
        retry_roles = []
        collect_company(c, cutoff, trial, retry_roles)
        # If the restart fails, the caller keeps the first partial pass and records the error.
        status.clear()
        status.update(trial)
        roles[first_role_index:] = retry_roles
        return
    except CollectionDeadline:
        raise
    except (Blocked, OSError, ValueError, KeyError, RuntimeError) as primary:
        if status["listed"]:
            raise
        attempts = []
        for alternative in c.get("fallbacks", []):
            if alternative.get("verified") is not True or alternative.get("type") not in ADAPTERS:
                continue
            if (source_host(alternative) == source_host(c) and is_source_restriction(primary)
                    and not isinstance(primary, RobotsPathExcluded)):
                continue
            remaining()
            source = {**alternative, "name": c["name"], "target": c.get("target")}
            trial = {"type": source["type"], "listed": 0, "kept": 0, "in_cities": 0, "error": None}
            fallback_roles = []
            try:
                collect_company(source, cutoff, trial, fallback_roles)
                if not trial["listed"]:
                    raise ValueError("No listings returned")
            except CollectionDeadline:
                raise
            except Exception as error:
                attempts.append({"source": source["type"], "error": f"{type(error).__name__}: {error}"})
                if not trial["listed"]:
                    continue
                trial["error"] = attempts[-1]["error"]
            status.update({key: value for key, value in trial.items() if key not in {"type", "closures"}})
            status.update(active_source=source["type"], primary_error=f"{type(primary).__name__}: {primary}")
            if attempts:
                status["fallback_errors"] = attempts
            roles.extend(fallback_roles)
            return
        if attempts:
            status["fallback_errors"] = attempts
        raise


SETTLED_SOURCE_STATES = {"ok", "partial", "empty"}


def defer_full_read(c, prev, now=None):
    """True when a slow source without listing dates was fully read recently enough to keep its last result.

    Sources set ``full_read_hours`` when every run would otherwise page their whole list. A source whose listing
    proved dated (``listing_dated``) stops at the collection window instead and is never deferred."""
    hours = c.get("full_read_hours")
    if not hours or not prev or prev.get("state") != "ok" or prev.get("listing_dated"):
        return False
    try:
        checked = dt.datetime.fromisoformat(prev["checked_at"])
    except (KeyError, TypeError, ValueError):
        return False
    now = now or dt.datetime.now(dt.timezone.utc)
    return checked.tzinfo is not None and (now - checked).total_seconds() < float(hours) * 3600


def prioritise(companies, previous):
    """Put sources that were not collected last run first, keeping config order otherwise.

    Paced groups (all Workday tenants) share one challenge budget, so the companies late in the group
    are the ones left blocked when it runs out. Starting each run with the companies that missed out
    last time spreads coverage across runs instead of always losing the same ones."""
    if not previous:
        return companies
    return sorted(companies, key=lambda c: (previous.get(c["name"]) or {}).get("state") in SETTLED_SOURCE_STATES)


def order_collection_lanes(lanes, previous):
    """Start longer lanes first within each retry priority, keeping sources on the same lane."""
    prior = previous or {}
    durations = {}
    for name, record in prior.items():
        record = record or {}
        seconds = record.get("seconds")
        if record.get("state") != "skipped" and type(seconds) in (int, float) and 0 <= seconds <= 3600:
            durations[name] = seconds
    fallback = (median(durations.values()) if durations else 0) or 1.0

    def priority(lane):
        first = prior.get(lane[0]["name"]) or {}
        settled = first.get("state") in SETTLED_SOURCE_STATES
        estimated_seconds = sum(durations.get(source["name"], fallback) for source in lane)
        return settled, -estimated_seconds

    return sorted(lanes, key=priority)


def collect(days, only=None, status_path=None, workers=1, deadline=None, previous=None,
            mode="full", known=None, apify_cache=None, audit_feed=None, audit_results=None):
    KNOWN_DETAILS.clear()
    KNOWN_DETAILS.update(known or {})
    if workers < 1:
        raise ValueError("workers must be at least 1")
    if mode not in ("full", "quick"):
        raise ValueError("mode must be 'full' or 'quick'")
    with open(CONFIG, encoding="utf-8") as f:
        registry = json.load(f)
    selected = (only,) if isinstance(only, str) and only else (only or ())
    selected = {name.casefold() for name in selected}
    retired = {name.casefold() for name in registry.get("retired_companies", [])}
    companies = prioritise([c for c in registry["companies"] if c["name"].casefold() not in retired], previous)
    if mode == "quick" and previous and not selected:
        companies, left = select_quick(companies, previous)
        log(f"Quick refresh: checking {len(companies)} sources, leaving {len(left)} for the full run")
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    status, roles, hosts = {}, {}, {}
    for c in companies:
        name, kind = c["name"], c.get("type")
        if selected and name.casefold() not in selected:
            continue
        status[name] = {"type": kind, "listed": 0, "in_cities": 0, "kept": 0, "error": None}
        career_url = c.get("supplied_career_url") or c.get("career_url")
        if career_url:
            status[name]["career_url"] = career_url
        if c.get("retired") or (c.get("enabled", True) is False and not selected):
            status[name]["disabled"] = True
            status[name]["error"] = c.get("reason") or "configured but not enabled"
        elif kind in ADAPTERS and not selected and defer_full_read(c, (previous or {}).get(name)):
            status[name]["deferred"] = True
            status[name]["error"] = (f"skipped: full list read within the last {c['full_read_hours']} hours; "
                                     "last result kept")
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
                    collect_with_fallback(c, cutoff, st, roles[name])
                    if not st["error"] and st.get("detail_errors"):
                        st["error"] = f"{st['detail_errors']} detail requests failed; partial results"
                    elif not st["error"] and st.get("detail_blocked"):
                        st["error"] = (f"{st['detail_blocked']} roles kept from the listing without a description "
                                       "(detail page blocked by a challenge)")
                except PortalRestricted as e:
                    st["error"] = f"blocked: {e}"
                except Blocked as e:
                    # A challenge on one Workday tenant says nothing about the next tenant's site, so only
                    # companies sharing the exact same host are skipped.
                    blocked[host_of(c)] = st["error"] = f"blocked: {e}"
                except Exception as e:
                    st["error"] = f"blocked: {e}" if is_source_restriction(e) else f"{type(e).__name__}: {e}"
                finally:
                    _company_deadline.reset(deadline_token)
            st["state"] = source_state(st)
            st["seconds"] = round(time.monotonic() - company_started, 1)
            st["checked_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            log(f"{name} ({st['seconds']:.1f}s): {st}")

    def supplement_restricted_sources():
        try:
            from .apify_workday import supplement
        except ImportError:  # Direct script invocation
            from apify_workday import supplement
        eligible = [c for c in companies if c["name"] in roles
                    and c.get("enabled", True)
                    and (c.get("type") == "workday" or (mode == "full" and c.get("apify_jobo_domain")))
                    and (status[c["name"]].get("state") in {"blocked", "partial"}
                         or re.search(r"^skipped after host was blocked:|^CollectionDeadline:|\bHTTP 5\d\d\b",
                                      status[c["name"]].get("error") or ""))]
        # The hosted full refresh has time after the native deadline for the independent index.
        extra = 120 if deadline is None and mode == "full" else 0
        supplement(eligible, cutoff, status, roles, apify_cache,
                   lambda: started + limit + extra - time.monotonic() if limit else float("inf"),
                   verify_jobo=verify_smartrecruiters_index_row)

    log(f"Checking {len(roles)} companies across {len(hosts)} hosts with up to {workers} workers")
    lanes = order_collection_lanes(hosts.values(), previous) if workers > 1 else hosts.values()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(collect_host, lanes))
    supplement_restricted_sources()
    if mode == "full" and audit_feed and audit_results:
        try:
            saved = json.loads(Path(audit_feed).read_text(encoding="utf-8"))
            current = [row for group in roles.values() for row in group]
            updates = audit_published_jobs(saved, current, companies)
            Path(audit_results).write_text(json.dumps(updates), encoding="utf-8")
        except (OSError, ValueError) as error:
            log(f"Published job audit unavailable: {type(error).__name__}")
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
def workday_detail_url(link):
    url = urllib.parse.urlsplit(link)
    host, path = url.hostname or "", url.path
    path = re.sub(r"^/[a-z]{2}-[a-z]{2}/", "/", path, flags=re.I).removesuffix("/apply")
    if host.endswith(".myworkdayjobs.com"):
        match = re.fullmatch(r"/([^/]+)(/job/.+)", path)
        if match:
            site, posting = match.groups()
            return f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}", posting
    elif host.endswith(".myworkdaysite.com"):
        match = re.fullmatch(r"/recruiting/([^/]+)/([^/]+)(/job/.+)", path)
        if match:
            tenant, site, posting = match.groups()
            return f"https://{host}/wday/cxs/{tenant}/{site}", posting
    return None


def published_job_detail(job, company):
    link = job["applyLink"]
    url = urllib.parse.urlsplit(link)
    host = url.hostname
    if url.scheme != "https" or not host or url.username or url.password:
        return {}
    workday = workday_detail_url(link)
    alternatives = [company, *company.get("fallbacks", [])]
    permitted = {config.get("host") for config in alternatives}
    permitted.update(urllib.parse.urlsplit(config.get(key) or "").hostname
                     for config in alternatives for key in ("career_url", "supplied_career_url"))
    if workday and (host in permitted or any(config.get("workday_host") == host for config in alternatives)):
        try:
            return workday_detail(*workday)
        except ValueError:
            return jsonld_detail(link, strict=False)
    if host == "jobs.smartrecruiters.com" and company.get("slug"):
        if url.path.lstrip("/").split("/", 1)[0].casefold() == company["slug"].casefold():
            return smartrecruiters_public_detail(link)
    if host not in permitted and not any(
        config.get("slug") and public_boards.is_job_url(config.get("type"), config["slug"], link)
        for config in alternatives
    ):
        return {}
    source = job.get("source")
    if source == "sf_rss" and SF_JOB_PATH.fullmatch(url.path):
        opener = urllib.request.build_opener(RobotsPolicy(), SuccessFactorsJobRedirect())
        return sf_detail(link, opener, employer=company.get("detail_employer"))
    if source == company.get("type") == "zwayam_location":
        posting = re.fullmatch(r".+/jobview/([a-z0-9_-]+)", url.path, re.I)
        ids = urllib.parse.parse_qs(url.query).get("id", [])
        if posting and len(ids) == 1 and ids[0] == str(job.get("reqId")) and ids[0].isdigit():
            return zwayam_detail(company, int(ids[0]), posting[1], None, require_date=False)
    return jsonld_detail(link, strict=False, fallback=siemens_posting if host == "jobs.siemens.com" else None)


def audit_published_jobs(saved, current, companies, *, budget=75, limit=32):
    """Revisit a rotating subset of missing details and old postings on full refreshes."""
    if not isinstance(saved, list):
        return []
    companies_by_name = {c["name"]: c for c in companies if c.get("enabled", True)}
    refreshed = {(row["company"], row["applyLink"]) for row in current if row.get("descriptionText")
                 and not row.get("detailPending") and not row.get("liveStatusUnverified")}
    now = _utcnow()
    pending, stale = [], []
    for row in saved:
        if not isinstance(row, dict) or not all(isinstance(row.get(field), str) and row[field]
                                                for field in ("id", "company", "applyLink")):
            continue
        if (row["company"] not in companies_by_name or row.get("status") == "closed"
                or (row.get("closingDate") or "9999") < today()
                or (row["company"], row["applyLink"]) in refreshed):
            continue
        if detail_is_fresh({"detailCheckedAt": row.get("detailAuditAt")}, now, 20):
            continue
        if row.get("detailPending") or row.get("liveStatusUnverified") or not row.get("descriptionText"):
            pending.append(row)
        elif not detail_is_fresh(row, now, 48):
            stale.append(row)
    lanes = {}
    now_wall = time.time()
    for candidates, quota in ((pending, limit * 3 // 4), (stale, limit - limit * 3 // 4)):
        counts = {}
        selected = 0
        for row in sorted(candidates, key=lambda row: row.get("detailAuditAt") or ""):
            if selected >= quota:
                break
            host = urllib.parse.urlsplit(row["applyLink"]).hostname
            if not host or counts.get(host, 0) >= 3 or RATE_STATE.get(host, {}).get("until", 0) > now_wall:
                continue
            group, interval = rate_group(host)
            lanes.setdefault(group if interval else host, []).append(row)
            counts[host] = counts.get(host, 0) + 1
            selected += 1

    expires = time.monotonic() + budget

    def audit_lane(rows):
        updates = []
        token = _company_deadline.set(expires)
        try:
            for row in rows:
                if time.monotonic() >= expires:
                    break
                update = {"id": row["id"], "applyLink": row["applyLink"],
                          "detailAuditAt": _utcnow().isoformat(timespec="seconds")}
                try:
                    detail = published_job_detail(row, companies_by_name[row["company"]])
                    reason = detail.get("closedReason")
                    closing = detail.get("closingDate")
                    description = detail.get("descriptionText")
                    if closing and closing < today():
                        reason = reason or f"official closing date {closing} passed"
                    if description and len(description) <= 360:
                        reason = reason or closed_posting_message(description)
                    if reason:
                        update["reason"] = reason
                    elif description and detail.get("open", True) and (
                        not detail.get("location") or location_ok(detail["location"])
                    ):
                        update["detail"] = {k: detail[k] for k in ("descriptionText", "postedDate",
                            "closingDate", "officialReqId", "officialApplicationUrl", "location") if detail.get(k)}
                        update["verifiedLocation"] = location_ok(detail.get("location"))
                except CollectionDeadline:
                    break
                except Exception as exc:
                    log(f"Could not recheck {row['company']} posting {row['id']}: {type(exc).__name__}")
                updates.append(update)
        finally:
            _company_deadline.reset(token)
        return updates

    with ThreadPoolExecutor(max_workers=4) as executor:
        updates = [update for lane in executor.map(audit_lane, lanes.values()) for update in lane]
    log(f"Rechecked {len(updates)} published jobs, recovered {sum('detail' in u for u in updates)} details, "
        f"confirmed {sum('reason' in u for u in updates)} closures")
    return updates


def check_one(link):
    """Return (alive, reason) for one official apply link. alive is None when we could not tell."""
    u = urllib.parse.urlparse(link)
    host, path = u.netloc, u.path
    try:
        if workday := workday_detail_url(link):
            det = workday_detail(*workday)
            return det["open"], det.get("closedReason", "") if not det["open"] else ""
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
            with open(CONFIG, encoding="utf-8") as registry:
                companies = json.load(registry)["companies"]
            if any(c.get("public_board") and c.get("slug", "").casefold() == slug.casefold() for c in companies):
                det = smartrecruiters_public_detail(link)
                return det.get("open", True), det.get("closedReason", "")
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
        if reason := closed_posting_message(page):
            return False, reason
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
    only = [argv[index + 1] for index, arg in enumerate(argv) if arg == "--company"]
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
    known = None
    if "--known" in argv:
        # Detail records from the published feed; an unreadable file only means every detail is fetched.
        try:
            with open(argv[argv.index("--known") + 1], encoding="utf-8") as f:
                known = json.load(f)
        except (OSError, ValueError):
            known = None
    mode = argv[argv.index("--mode") + 1] if "--mode" in argv else os.getenv("FEED_MODE", "full")
    robots_cache = argv[argv.index("--robots-cache") + 1] if "--robots-cache" in argv else None
    if robots_cache:
        load_robots_cache(robots_cache)
    rate_state = argv[argv.index("--rate-state") + 1] if "--rate-state" in argv else None
    if rate_state:
        load_rate_state(rate_state)
    detail_cache = argv[argv.index("--detail-cache") + 1] if "--detail-cache" in argv else None
    if detail_cache:
        known = {**load_detail_cache(detail_cache), **(known or {})}
    try:
        apify_cache = argv[argv.index("--apify-cache") + 1] if "--apify-cache" in argv else None
        collect(days, only, status_path, workers, previous=previous, mode=mode, known=known,
                apify_cache=apify_cache,
                audit_feed=argv[argv.index("--audit-feed") + 1] if "--audit-feed" in argv else None,
                audit_results=argv[argv.index("--audit-results") + 1] if "--audit-results" in argv else None)
    finally:
        if robots_cache:
            save_robots_cache(robots_cache)
        if rate_state:
            save_rate_state(rate_state)
        if detail_cache:
            save_detail_cache(detail_cache)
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
