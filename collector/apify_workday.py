"""Optional independent Workday listing index; never a live completeness claim."""
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request

from .locations import location_ok

ACTOR_URL = "https://api.apify.com/v2/acts/mobiusengine~workday-jobs-api/run-sync-get-dataset-items"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(c, cutoff, timeout=30):
    """Fetch one bounded company query. No resume/profile data is transmitted."""
    token = os.getenv("APIFY_TOKEN")
    if not token or os.getenv("APIFY_WORKDAY_FALLBACK") != "1":
        return []
    days = max(1, min(365, (dt.date.today() - dt.date.fromisoformat(cutoff)).days))
    payload = {"companies": [c.get("apify_company") or c["name"]],
               "countries": ["IN"], "locations": ["Mumbai", "Navi Mumbai", "Thane"],
               "postedWithinDays": days, "descriptionPreview": False, "maxItems": 100}
    query = urllib.parse.urlencode({"timeout": min(30, int(timeout)), "maxTotalChargeUsd": "0.02"})
    req = urllib.request.Request(ACTOR_URL + "?" + query,
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
        data = json.loads(response.read(2_000_001))
    if not isinstance(data, list) or len(data) > 100:
        raise ValueError("Invalid or oversized Apify response")
    return data


def normalize(c, rows, cutoff):
    """Accept only configured Workday tenant/site, dated Mumbai India listings."""
    host, site = c.get("host", ""), c.get("site", "")
    if not host or not site:
        return []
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
        url = item.get("apply_url") or item.get("url")
        if not isinstance(url, str):
            continue
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or u.netloc.lower() != host.lower():
            continue
        path = re.sub(r"^/[a-z]{2}-[A-Z]{2}/", "/", u.path)
        prefix = ("/recruiting/" + c.get("tenant", "") + "/" + site
                  if host.endswith(".myworkdaysite.com") else "/" + site)
        if not path.startswith(prefix + "/job/"):
            continue
        req = path.rsplit("_", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9-]*[0-9][A-Za-z0-9-]*", req):
            continue
        title, posted = item.get("title"), item.get("date_posted")
        if not isinstance(title, str) or not title.strip() or not isinstance(posted, str):
            continue
        try:
            date = dt.date.fromisoformat(posted[:10]).isoformat()
        except ValueError:
            continue
        if not cutoff <= date <= dt.date.today().isoformat():
            continue
        result.append({"company": c["name"], "target": bool(c.get("target")),
                       "title": title.strip(), "location": loc, "city": "Mumbai",
                       "postedDate": date, "closingDate": None, "reqId": req,
                       "applyLink": urllib.parse.urlunsplit(("https", host, u.path, "", "")),
                       "descriptionText": "", "source": "workday", "detailPending": True,
                       "listingProvenance": "apify", "liveStatusUnverified": True})
    return result
