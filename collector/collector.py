#!/usr/bin/env python3
"""Live job collector for Meet's role feed (Mumbai MMR, Pune, Gurugram/Noida, Bengaluru).

Reads openings straight from each company's own hiring system, as listed in
ats_config.json next to this file, so titles, posting dates and apply links are
the company's own. Standard library only.

Usage
  python3 collector.py [--days 2] [--company NAME] [--status status.json] [--workers 1]
      Prints one JSON line per role in Mumbai MMR, Pune, Gurugram/Noida or Bengaluru whose title fits
      Meet's areas and that was posted in the last N days (by the company's date).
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
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import cache

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "ats_config.json")
UA = "job-feed-collector/1.0 (personal job search)"
PAUSE = 1.0  # seconds between requests to the same system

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


# ---------------------------------------------------------------- helpers
def http(url, body=None, accept="application/json", headers=None, timeout=40):
    """GET (or POST JSON) and return (status, text), stopping on rate limits."""
    h = {"User-Agent": UA, "Accept": accept}
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        with e:
            if e.code == 429 or e.headers.get("cf-mitigated", "").lower() == "challenge":
                raise Blocked(f"HTTP {e.code} (challenge/rate limit) from {urllib.parse.urlparse(e.url).netloc}") from e
            return e.code, e.read().decode("utf-8", "ignore")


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
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return None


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

def workday(c):
    host, tenant, site = c["host"], c["tenant"], c["site"]
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    public = f"https://{host}/en-US/recruiting/{tenant}/{site}" if "myworkdaysite" in host else f"https://{host}/en-US/{site}"
    seen = set()
    for term in c.get("search_terms", CITY_TERMS):
        offset = 0
        while offset < 200:
            d = get_json(f"{base}/jobs", {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": term})
            posts = d.get("jobPostings", [])
            for p in posts:
                path = p.get("externalPath", "")
                if not path or path in seen:
                    continue
                seen.add(path)
                yield {"title": p.get("title", ""), "location": p.get("locationsText", ""),
                       "reqId": (p.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0],
                       "applyLink": public + path, "postedDate": None,
                       "detail": lambda path=path: workday_detail(base, path)}
            offset += 20
            if offset >= d.get("total", 0) or not posts:
                break
            time.sleep(PAUSE)
        time.sleep(PAUSE)


def workday_detail(base, path):
    status, text = http(f"{base}{path}")
    if status in (404, 410):
        return {"open": False, "descriptionText": "", "postedDate": None}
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
        facets = get_json(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=locationsFacet"
                          f"&finder=findReqs;siteNumber={site},keyword={term},facetsList=LOCATIONS,limit=1")
        loc_ids += [f["Id"] for f in facets["items"][0].get("locationsFacet", [])
                    if location_ok(f.get("Name", "")) and f["Id"] not in loc_ids]
        time.sleep(PAUSE)
    for loc_id in loc_ids:
        offset = 0
        while True:
            d = get_json(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                         f"&finder=findReqs;siteNumber={site},locationId={loc_id},sortBy=POSTING_DATES_DESC,"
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
            time.sleep(PAUSE)


def oracle_detail(api, site, rid):
    d = get_json(f'{api}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true'
                 f'&finder=ById;Id="{rid}",siteNumber={site}')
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
            time.sleep(PAUSE)
        time.sleep(PAUSE)


def eightfold_detail(host, domain, pid):
    status, text = http(f"https://{host}/api/pcsx/position_details?position_id={pid}&domain={domain}&hl=en")
    d = json.loads(text).get("data") if status == 200 else None
    if not d:
        return {"open": False, "descriptionText": "", "postedDate": None}
    return {"postedDate": to_date(d.get("postedTs")), "descriptionText": strip_html(d.get("jobDescription")),
            "open": True}


def smartrecruiters(c):
    slug = c["slug"]
    offset = 0
    while True:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=in&limit=100&offset={offset}")
        for p in d.get("content", []):
            loc = p.get("location") or {}
            pid = p["id"]
            yield {"title": p.get("name", ""),
                   "location": ("Remote India" if loc.get("remote") is True and str(loc.get("country", "")).lower() in {"in", "india"} else loc.get("fullLocation") or f"{loc.get('city', '')}, {loc.get('region', '')}"),
                   "reqId": p.get("refNumber") or pid, "postedDate": to_date(p.get("releasedDate")),
                   "applyLink": f"https://jobs.smartrecruiters.com/{slug}/{pid}",
                   "detail": lambda pid=pid: smartrecruiters_detail(slug, pid)}
        offset += 100
        if offset >= d.get("totalFound", 0):
            break
        time.sleep(PAUSE)


def smartrecruiters_detail(slug, pid):
    status, text = http(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}")
    if status != 200:
        return {"open": False, "descriptionText": "", "postedDate": None}
    d = json.loads(text)
    secs = (d.get("jobAd") or {}).get("sections", {})
    body = "\n".join(strip_html(s.get("text")) for s in secs.values() if isinstance(s, dict))
    return {"postedDate": to_date(d.get("releasedDate")), "descriptionText": body, "open": d.get("active", True)}


def lever(c):
    slug = c["slug"]
    for p in get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json"):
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
        time.sleep(PAUSE)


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
        time.sleep(PAUSE)


def radancy(c):
    """Radancy/TalentBrew career sites: the search page's own results endpoint, then JSON-LD on each job page."""
    host = c["host"]
    seen = set()
    pattern = r'href="(/en/job/[^"]+)"[^>]*>.*?<h[23][^>]*>(.*?)</h[23]>.*?job-location[^>]*>(.*?)</span>'
    for term in c.get("search_terms", CITY_TERMS):
        url = (f"https://{host}/en/search-jobs/results?ActiveFacetID=0&CurrentPage=1&RecordsPerPage=100"
               f"&Keywords={urllib.parse.quote(term)}"
               "&Location=&SearchResultsModuleName=Search+Results&SearchFiltersModuleName=Search+Filters"
               "&SortCriteria=0&SortDirection=0&SearchType=5")
        d = get_json(url, headers={"X-Requested-With": "XMLHttpRequest"})
        for link, title, loc in re.findall(pattern, d.get("results", ""), re.S):
            if link in seen:
                continue
            seen.add(link)
            full = f"https://{host}{link}"
            yield {"title": strip_html(title), "location": strip_html(loc), "reqId": link.rstrip("/").rsplit("/", 1)[-1],
                   "postedDate": None, "applyLink": full, "detail": lambda full=full: jsonld_detail(full)}
        time.sleep(PAUSE)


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
        time.sleep(PAUSE)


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
        time.sleep(PAUSE)


def bofa(c):
    """careers.bankofamerica.com: the job search page's own JSON service (newest first), filtered by location later."""
    host = c["host"]
    start = 0
    while start < 3000:
        d = get_json(f"https://{host}/services/jobssearchservlet?start={start}&rows=500&search=getAllJobs",
                     accept="application/json, text/html")
        jobs = d.get("jobsList", [])
        for j in jobs:
            loc = f"{j.get('city', '')}, {j.get('country', '')} | {j.get('additionalLocations') or ''}"
            full = f"https://{host}{j['jcrURL']}"
            yield {"title": j.get("postingTitle", ""), "location": loc, "reqId": j.get("jobRequisitionId"),
                   "postedDate": to_date(j.get("postedDate")), "applyLink": full,
                   "detail": lambda full=full: jsonld_detail(full)}
        start += len(jobs)
        if not jobs or start >= d.get("totalMatches", 0):
            break
        time.sleep(PAUSE * 2)


def jsonld_detail(url):
    status, page = http(url, accept="text/html")
    if status != 200:
        return {"open": False, "descriptionText": "", "postedDate": None}
    jp = jsonld_posting(page) or {}
    expired = to_date(jp.get("validThrough"))
    locations = jp.get("jobLocation") or []
    locations = locations if isinstance(locations, list) else [locations]
    parts = []
    for loc in locations:
        address = loc.get("address", {}) if isinstance(loc, dict) else {}
        if isinstance(address, dict):
            parts.append(", ".join(str(address[k]) for k in ("addressLocality", "addressRegion", "addressCountry") if isinstance(address.get(k), str)))
    return {"location": " | ".join(filter(None, parts)), "postedDate": to_date(jp.get("datePosted")), "descriptionText": strip_html(jp.get("description", "")),
            "open": bool(jp) and not (expired and expired < today()), "closingDate": expired}


ADAPTERS = {"workday": workday, "oracle": oracle, "eightfold": eightfold, "smartrecruiters": smartrecruiters,
            "lever": lever, "greenhouse": greenhouse, "amazon": amazon, "sf_rss": sf_rss, "radancy": radancy,
            "paradox": paradox, "icims": icims, "bofa": bofa}

# These adapters use a shared URL regardless of the company slug.
SHARED_HOSTS = {"smartrecruiters": "api.smartrecruiters.com", "lever": "api.lever.co",
                "greenhouse": "boards-api.greenhouse.io", "amazon": "www.amazon.jobs"}


# ---------------------------------------------------------------- collect
def collect_company(c, cutoff, status, roles):
    for stub in ADAPTERS[c["type"]](c):
        status["listed"] += 1
        if not location_ok(stub["location"]) and not (c.get("detail_location") and stub["location"]):
            continue
        status["in_cities"] += 1
        if not title_ok(stub["title"]) or (stub["postedDate"] and stub["postedDate"] < cutoff):
            continue
        try:
            det = stub["detail"]()
        except Blocked:
            raise
        except Exception as e:  # one bad detail page should not stop the company
            status["detail_errors"] = status.get("detail_errors", 0) + 1
            log(f"{c['name']}: detail failed for {stub['applyLink']}: {e}")
            continue
        posted = det.get("postedDate") or stub["postedDate"]
        if not det.get("open", True) or not posted or posted < cutoff:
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
                      "descriptionText": det.get("descriptionText", ""), "source": c["type"]})
        time.sleep(PAUSE / 2)


def collect(days, only=None, status_path=None, workers=1):
    if workers < 1:
        raise ValueError("workers must be at least 1")
    with open(CONFIG, encoding="utf-8") as f:
        companies = json.load(f)["companies"]
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    status, roles, hosts = {}, {}, {}
    for c in companies:
        name, kind = c["name"], c.get("type")
        if only and name.lower() != only.lower():
            continue
        status[name] = {"type": kind, "listed": 0, "in_cities": 0, "kept": 0, "error": None}
        if kind in ADAPTERS:
            host = SHARED_HOSTS.get(kind) or c.get("host") or kind
            hosts.setdefault(host.lower().rstrip("."), []).append(c)
            roles[name] = []
        else:
            status[name]["error"] = c.get("reason") or "no machine-readable listing configured"

    def collect_host(group):
        blocked = None
        for index, c in enumerate(group):
            name = c["name"]
            st = status[name]
            started = time.monotonic()
            if blocked is None:
                if index:
                    time.sleep(PAUSE)
                try:
                    collect_company(c, cutoff, st, roles[name])
                    if st.get("detail_errors"):
                        st["error"] = f"{st['detail_errors']} detail requests failed; partial results"
                except Blocked as e:
                    blocked = st["error"] = f"blocked: {e}"
                except Exception as e:
                    st["error"] = f"{type(e).__name__}: {e}"
            else:
                st["error"] = f"skipped after host was {blocked}"
            log(f"{name} ({time.monotonic() - started:.1f}s): {st}")

    started = time.monotonic()
    log(f"Checking {len(roles)} companies across {len(hosts)} hosts with up to {workers} workers")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(collect_host, hosts.values()))
    for company_roles in roles.values():
        for role in company_roles:
            print(json.dumps(role, ensure_ascii=False), flush=True)
    if status_path:
        with open(status_path, "w", encoding="utf-8") as f:
            json.dump(status, f, indent=1)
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
            return status == 200, f"HTTP {status}"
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
        time.sleep(PAUSE)


def main(argv):
    if argv and argv[0] == "check":
        return check(argv[1])
    days = int(argv[argv.index("--days") + 1]) if "--days" in argv else 2
    only = argv[argv.index("--company") + 1] if "--company" in argv else None
    status_path = argv[argv.index("--status") + 1] if "--status" in argv else None
    workers = int(argv[argv.index("--workers") + 1]) if "--workers" in argv else 1
    collect(days, only, status_path, workers)


if __name__ == "__main__":
    main(sys.argv[1:])
