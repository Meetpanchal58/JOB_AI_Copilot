"""Request and inventory contracts shared by public ATS collection and discovery."""
import re
from urllib.parse import quote, urlsplit

HOSTS = {
    "ashby": "api.ashbyhq.com",
    "greenhouse": "boards-api.greenhouse.io",
    "lever": "api.lever.co",
    "smartrecruiters": "api.smartrecruiters.com",
}


def endpoint(kind, config, *, offset=0):
    slug = quote(config["slug"], safe="")
    if kind == "ashby":
        return f"https://{HOSTS[kind]}/posting-api/job-board/{slug}"
    if kind == "greenhouse":
        return f"https://{HOSTS[kind]}/v1/boards/{slug}/jobs?content=true"
    if kind == "lever":
        host = config.get("api_host", HOSTS[kind])
        if host not in {"api.lever.co", "api.eu.lever.co"}:
            raise ValueError("Unsupported Lever API host")
        return f"https://{host}/v0/postings/{slug}?mode=json"
    if kind != "smartrecruiters":
        raise ValueError(f"Unsupported public board {kind}")
    return f"https://{HOSTS['smartrecruiters']}/v1/companies/{slug}/postings?limit=100&offset={offset}"


def rows(kind, payload):
    if kind == "lever":
        postings, total = payload, None
    elif isinstance(payload, dict):
        postings = payload.get("jobs") if kind != "smartrecruiters" else payload.get("content")
        total = ((payload.get("meta") or {}).get("total") if kind == "greenhouse"
                 else payload.get("totalFound") if kind == "smartrecruiters" else None)
    else:
        raise ValueError(f"{kind} inventory is not a JSON object")
    if not isinstance(postings, list) or any(not isinstance(row, dict) for row in postings):
        raise ValueError(f"{kind} inventory did not return a postings list")
    if kind == "smartrecruiters":
        if type(total) is not int or total < len(postings):
            raise ValueError("SmartRecruiters returned an invalid inventory count")
        return postings, total
    if total is not None and (type(total) is not int or total != len(postings)):
        raise ValueError(f"{kind} inventory total differs from returned count")
    if kind == "ashby":
        postings = [row for row in postings if row.get("isListed") is not False]
    field = "jobUrl" if kind == "ashby" else "id"
    ids = [row.get(field) for row in postings]
    if any(type(value) not in (int, str) or not value for value in ids):
        raise ValueError(f"{kind} inventory has a missing or invalid {field}")
    if len({str(value).casefold() for value in ids}) != len(postings):
        raise ValueError(f"{kind} inventory returned duplicate postings")
    return postings, len(postings)


def ashby_location(row):
    locations = [row.get("location")]
    locations.extend(location.get("location") for location in row.get("secondaryLocations") or ()
                     if isinstance(location, dict))
    if row.get("isRemote") or row.get("workplaceType") == "Remote":
        countries = [(row.get("address") or {}).get("postalAddress") or {}]
        countries.extend((item.get("address") or {}).get("postalAddress") or {}
                         for item in row.get("secondaryLocations") or () if isinstance(item, dict))
        if any(str(item.get("addressCountry", "")).casefold() in {"india", "in"} for item in countries):
            locations.append("Remote India")
    return " | ".join(dict.fromkeys(location for location in locations if isinstance(location, str) and location))


def is_job_url(kind, slug, link):
    parts = urlsplit(link)
    path = parts.path.strip("/").split("/")
    if (parts.scheme != "https" or not path or path[0].casefold() != slug.casefold()
            or not re.fullmatch(r"[a-z0-9_-]+", path[-1], re.I)):
        return False
    if kind == "greenhouse":
        return (parts.netloc in {"boards.greenhouse.io", "job-boards.greenhouse.io"}
                and len(path) == 3 and path[1] == "jobs" and path[2].isdigit())
    domains = {"ashby": {"jobs.ashbyhq.com"}, "lever": {"jobs.lever.co", "jobs.eu.lever.co"}}
    return len(path) == 2 and parts.netloc in domains.get(kind, set())
