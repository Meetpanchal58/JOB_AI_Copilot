"""Optional Apify listing indexes for restricted employer boards."""
import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from decimal import Decimal
from pathlib import Path

try:
    from .locations import location_ok
except ImportError:  # Direct collector script invocation
    from locations import location_ok

ACTOR_URL = "https://api.apify.com/v2/acts/mobiusengine~workday-jobs-api/run-sync-get-dataset-items"


FANTASTIC_ACTOR_URL = ACTOR_URL.replace("mobiusengine~", "fantastic-jobs~")
FANTASTIC_ITEM_LIMIT = 200
FANTASTIC_CHARGE_CAP = "0.06"
JOBO_ACTOR_URL = "https://api.apify.com/v2/acts/jobo.world~ats-jobs-api/run-sync-get-dataset-items"
JOBO_ITEM_LIMIT = 10
JOBO_CHARGE_CAPS = {"smartrecruiters": "0.045", "workday": "0.21"}
MAX_REFRESH_CHARGE_USD = Decimal("0.50")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


BATCH_SIZE = 25
ITEM_LIMIT = 600
CACHE_SECONDS = 24 * 60 * 60
CHARGE_CAP = "0.02"


def fetch(companies, days, timeout):
    """Query the independent index using its published Actor input schema."""
    payload = {"companies": companies, "countries": ["IN"],
               "locations": ["Mumbai", "Navi Mumbai", "Thane"],
               "postedWithinDays": days, "descriptionPreview": False, "maxItems": ITEM_LIMIT}
    return request_rows(ACTOR_URL, payload, timeout, CHARGE_CAP, ITEM_LIMIT)


def fetch_fantastic(companies, timeout):
    payload = {"organizationSearch": companies,
               "locationSearch": ["Mumbai", "Navi Mumbai", "Thane"],
               "limit": FANTASTIC_ITEM_LIMIT, "includeCompanyDetails": False}
    rows = request_rows(FANTASTIC_ACTOR_URL, payload, timeout, FANTASTIC_CHARGE_CAP, FANTASTIC_ITEM_LIMIT)
    # This actor uses country names. Keep the shared validation on country codes.
    for row in rows:
        countries = row.get("countries_derived")
        if isinstance(countries, list) and "India" in countries:
            row["countries_derived"] = ["IN"]
    return rows


def fetch_jobo(domains, days, timeout, *, source="smartrecruiters"):
    limit = 50 if source == "workday" else JOBO_ITEM_LIMIT
    charge = JOBO_CHARGE_CAPS[source]
    payload = {"companies_include": domains, "sources": [source],
               "locations": ["Mumbai", "Navi Mumbai", "Thane"],
               "posted_after": f"{days} days ago", "page_size": limit}
    return request_rows(JOBO_ACTOR_URL, payload, timeout, charge, limit)


def request_rows(url, payload, timeout, charge_cap, item_limit):
    token = os.environ["APIFY_TOKEN"]
    query = urllib.parse.urlencode({"timeout": min(30, int(timeout)), "maxTotalChargeUsd": charge_cap})
    req = urllib.request.Request(url + "?" + query,
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
        body = response.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("Oversized Apify response")
    data = json.loads(body)
    # Keep mixed-source rows in the batch count so that saturation still triggers splitting.
    # normalize() accepts only Workday rows for the configured board.
    if not isinstance(data, list) or len(data) > item_limit or any(
        not isinstance(item, dict) or not isinstance(item.get("source"), str) or not item["source"].strip()
        for item in data
    ):
        raise ValueError("Invalid Apify response")
    return data


def company_alias(company):
    return company.get("apify_company") or company["name"]


def cache_key(company, days):
    if company.get("apify_jobo_domain"):
        return json.dumps([JOBO_ACTOR_URL, company["name"], company["apify_jobo_domain"],
                           company.get("slug") or company.get("site"), company.get("host"),
                           bool(company.get("target")), days])
    site = company.get("site")
    alias = company.get("apify_site") or site
    boards = sorted({site, alias}) if site and alias != site else site
    actor = FANTASTIC_ACTOR_URL if company.get("apify_fantastic") else ACTOR_URL
    key = [actor, company["name"], company_alias(company), company.get("host"),
           company.get("tenant"), boards, bool(company.get("target")), days]
    if company.get("apify_req_pattern"):
        key.append(company["apify_req_pattern"])
    if company.get("apify_primary_mumbai"):
        key.append("primary_mumbai")
    return json.dumps(key)


def read_cache(path, now):
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(entries, dict):
        return {}
    return {key: entry for key, entry in entries.items()
            if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float))
            and 0 <= now - entry["at"] < CACHE_SECONDS and isinstance(entry.get("rows"), list)
            and all(isinstance(row, dict) and all(isinstance(row.get(field), str)
                        for field in ("reqId", "postedDate", "applyLink")) for row in entry["rows"])
            and isinstance(entry.get("summary"), dict) and not entry["summary"].get("possibly_truncated")}


def save_cache(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(entries, output, ensure_ascii=False)
            output.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def supplement(companies, cutoff, statuses, roles, cache_path, remaining, *, verify_jobo=None):
    """Read fresh per-company results or fetch all cache misses in provider-sized batches."""
    if not companies:
        return
    if not os.getenv("APIFY_TOKEN"):
        for company in companies:
            statuses[company["name"]]["apify_fallback"] = {"error": "missing_token"}
        return
    # A cached query may cross midnight. Include an extra day and enforce the actual cutoff locally.
    days = max(1, min(365, (dt.date.today() - dt.date.fromisoformat(cutoff)).days + 1))
    cache_path = Path(cache_path or ".apify-workday-cache.json")
    entries = read_cache(cache_path, time.time())
    pending = []
    for company in companies:
        entry = entries.get(cache_key(company, days))
        if entry is None:
            pending.append(company)
        else:
            add_rows(company, entry, cutoff, statuses, roles, cached=True, verify_jobo=verify_jobo)

    earliest = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    reserved = Decimal(0)
    calls = 0

    def reserve(charge_cap):
        nonlocal reserved, calls
        amount = Decimal(charge_cap)
        if reserved + amount > MAX_REFRESH_CHARGE_USD:
            return False
        reserved += amount
        calls += 1
        return True

    def publish(batch, rows, *, truncated=False, error=None):
        complete = not truncated and error is None
        for company in batch:
            summary = {"batch_rows": len(rows), "possibly_truncated": truncated, "live_verified": False}
            if error:
                summary["error"] = error
            jobo = company.get("apify_jobo_domain")
            normalize_rows = normalize_jobo if jobo and company.get("type") != "workday" else normalize
            entry = {"at": time.time(), "rows": normalize_rows(company, rows, earliest), "summary": summary}
            if complete:
                entries[cache_key(company, days)] = entry
            add_rows(company, entry, cutoff, statuses, roles, cached=False, verify_jobo=verify_jobo)
        if complete:
            try:
                save_cache(cache_path, entries)
            except OSError:
                for company in batch:
                    statuses[company["name"]]["apify_fallback"]["cache_error"] = "write failed"

    def run(batch, parent_rows=None):
        budget = min(30, remaining())
        if budget < 2:
            publish(batch, parent_rows or [], truncated=parent_rows is not None, error="deadline")
            return
        fantastic = batch[0].get("apify_fantastic")
        if not reserve(FANTASTIC_CHARGE_CAP if fantastic else CHARGE_CAP):
            publish(batch, parent_rows or [], truncated=parent_rows is not None, error="charge_budget")
            return
        try:
            aliases = list(dict.fromkeys(map(company_alias, batch)))
            rows = fetch_fantastic(aliases, budget) if fantastic else fetch(aliases, days, budget)
        except Exception as error:
            # Exception messages can contain private provider request/response data.
            publish(batch, parent_rows or [], truncated=parent_rows is not None, error=type(error).__name__)
            return
        truncated = len(rows) == (FANTASTIC_ITEM_LIMIT if fantastic else ITEM_LIMIT)
        if truncated and len(batch) > 1:
            # Keep usable rows from this response if a narrower query fails.
            midpoint = len(batch) // 2
            run(batch[:midpoint], rows)
            run(batch[midpoint:], rows)
            return
        publish(batch, rows, truncated=truncated)

    for source in ("smartrecruiters", "workday"):
        jobo = [company for company in pending if company.get("apify_jobo_domain")
                and company.get("type", "smartrecruiters") == source]
        if not jobo:
            continue
        budget = min(30, remaining())
        if budget < 2:
            publish(jobo, [], error="deadline")
            continue
        if not reserve(JOBO_CHARGE_CAPS[source]):
            publish(jobo, [], error="charge_budget")
            continue
        domains = list(dict.fromkeys(c["apify_jobo_domain"] for c in jobo))
        try:
            if source == "workday":
                rows = fetch_jobo(domains, days, budget, source=source)
                publish(jobo, list(jobo_workday_rows(rows)), truncated=len(rows) == 50)
            else:
                rows = fetch_jobo(domains, days, budget)
                publish(jobo, rows, truncated=len(rows) == JOBO_ITEM_LIMIT)
        except Exception as error:
            publish(jobo, [], error=type(error).__name__)

    for fantastic in (False, True):
        group = [company for company in pending if not company.get("apify_jobo_domain")
                 and bool(company.get("apify_fantastic")) == fantastic]
        for start in range(0, len(group), BATCH_SIZE):
            run(group[start:start + BATCH_SIZE])
    print(f"Apify fallback: {calls} provider calls, USD {reserved} reserved at request caps, "
          f"{len(companies) - len(pending)} cached company results", file=sys.stderr)


def workday_path(url):
    if not isinstance(url, str):
        return None
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    decoded = urllib.parse.unquote(parsed.path)
    if (parsed.scheme != "https" or any(part in (".", "..") for part in decoded.split("/"))
            or decoded.count("/") != parsed.path.count("/") or "\\" in decoded or "%" in decoded
            or any(ord(char) < 32 for char in decoded)):
        return None
    path = re.sub(r"^/[a-z]{2}-[a-z]{2}/", "/", parsed.path, flags=re.I).rstrip("/")
    return parsed.netloc.lower(), path.removesuffix("/apply")


def add_rows(company, entry, cutoff, statuses, roles, *, cached, verify_jobo=None):
    name = company["name"]
    status = statuses[name]
    existing = [*roles[name], *status.get("closures", [])]
    identities = {str(row.get("reqId") or "").casefold() for row in existing}
    paths = {workday_path(row.get("applyLink")) for row in existing}
    matched = added = verified = 0
    for row in entry["rows"]:
        if not cutoff <= row["postedDate"] <= dt.date.today().isoformat():
            continue
        matched += 1
        identity = row["reqId"].casefold()
        path = workday_path(row["applyLink"])
        if identity in identities or (path and path in paths):
            continue
        if company.get("apify_jobo_domain") and company.get("type") != "workday":
            try:
                detail = verify_jobo(row) if verify_jobo else None
            except Exception:
                continue
            if not detail:
                continue
            row = {**row, **detail}
            verified += 1
        identities.add(identity)
        paths.add(path)
        roles[name].append(row)
        added += 1
    status["apify_fallback"] = {**entry["summary"], "matched": matched, "accepted": added, "cached": cached}
    if company.get("apify_jobo_domain"):
        status["apify_fallback"].update(provider="jobo", live_verified=bool(verified), verified=verified)



def normalize(c, rows, cutoff):
    """Accept only configured Workday tenant/site, dated Mumbai India listings."""
    host, site = c.get("host", ""), c.get("site", "")
    if not host or not site:
        return []
    root = "/recruiting/" + c.get("tenant", "") + "/" if host.endswith(".myworkdaysite.com") else "/"
    prefixes = tuple(root + board + "/job/" for board in {site, c.get("apify_site") or site})
    id_pattern = c.get("apify_req_pattern", r"[A-Za-z0-9-]*[0-9][A-Za-z0-9-]*")
    identifier_pattern = re.compile(r"_(?:" + id_pattern + r")$")
    result = []
    for item in rows:
        if not isinstance(item, dict) or item.get("source") != "workday":
            continue
        countries = item.get("countries_derived")
        locations = item.get("locations_derived")
        if not isinstance(countries, list) or "IN" not in countries or not isinstance(locations, list):
            continue
        loc = " | ".join(x for x in locations if isinstance(x, str) and location_ok(x))
        if not loc:
            continue
        path = posting_path = None
        for url in (item.get("apply_url"), item.get("url")):
            candidate = workday_path(url)
            if candidate and candidate[0] == host.lower() and candidate[1].startswith(prefixes):
                path = candidate[1]
                posting_path = urllib.parse.urlsplit(url).path.rstrip("/").removesuffix("/apply")
                break
        if posting_path is None:
            continue
        if c.get("apify_primary_mumbai"):
            primary = path.split("/job/", 1)[-1].split("/", 1)[0]
            if not location_ok(urllib.parse.unquote(primary).replace("-", " ")):
                continue
        slug = path.rsplit("/", 1)[-1]
        identifier = identifier_pattern.search(slug)
        if not identifier:
            continue
        req = identifier[0][1:]
        title, posted = item.get("title"), item.get("date_posted")
        if not isinstance(title, str) or not title.strip() or not isinstance(posted, str):
            continue
        try:
            date = (dt.datetime.fromisoformat(posted).date() if "T" in posted
                    else dt.date.fromisoformat(posted)).isoformat()
        except ValueError:
            continue
        if not cutoff <= date <= dt.date.today().isoformat():
            continue
        result.append({"company": c["name"], "target": bool(c.get("target")),
                       "title": title.strip(), "location": loc, "city": "Mumbai",
                       "postedDate": date, "closingDate": None, "reqId": req,
                       "applyLink": urllib.parse.urlunsplit(("https", host, posting_path, "", "")),
                       "descriptionText": "", "source": "workday", "detailPending": True,
                       "listingProvenance": "apify", "liveStatusUnverified": True})
    return result


def normalize_jobo(company, rows, cutoff):
    """Allow only dated Mumbai postings on the configured SmartRecruiters board."""
    result = []
    for row in rows:
        req, title, url = (row.get(key) for key in ("external_id", "title", "listing_url"))
        if row.get("source") != "smartrecruiters" or not all(isinstance(v, str) and v for v in (req, title, url)):
            continue
        prefix = "https://jobs.smartrecruiters.com/" + company["slug"] + "/"
        if not re.fullmatch(re.escape(prefix) + r"[0-9]+(?:-[a-zA-Z0-9-]+)?", url):
            continue
        if url.removeprefix(prefix).split("-", 1)[0] != req:
            continue
        locations = row.get("locations")
        if not isinstance(locations, list):
            continue
        city = next((loc["city"] for loc in locations if isinstance(loc, dict)
                     and loc.get("country") == "India" and isinstance(loc.get("city"), str)
                     and location_ok(loc["city"])), None)
        try:
            posted = dt.datetime.fromisoformat(row.get("date_posted")).date().isoformat()
        except (TypeError, ValueError):
            continue
        if not city or not cutoff <= posted <= dt.date.today().isoformat():
            continue
        result.append({"company": company["name"], "target": bool(company.get("target")),
                       "title": title.strip(), "location": city + ", India", "city": "Mumbai",
                       "postedDate": posted, "closingDate": None, "reqId": req,
                       "applyLink": url, "source": "smartrecruiters",
                       "listingProvenance": "apify"})
    return result


def jobo_workday_rows(rows):
    """Map Jobo's Workday discovery records to the common index validation shape."""
    for row in rows:
        locations = row.get("locations")
        if row.get("source") != "workday" or not isinstance(locations, list):
            continue
        cities = [loc["city"] for loc in locations if isinstance(loc, dict)
                  and loc.get("country") == "India" and isinstance(loc.get("city"), str)]
        if cities:
            yield {"source": "workday", "url": row.get("listing_url"),
                   "apply_url": row.get("apply_url"), "title": row.get("title"),
                   "date_posted": row.get("date_posted"), "countries_derived": ["IN"],
                   "locations_derived": cities}
