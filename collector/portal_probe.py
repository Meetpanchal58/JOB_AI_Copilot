"""Read-only browser discovery probe; does not publish unverified jobs."""
import argparse
import json
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

CONFIG = Path(__file__).with_name("ats_config.json")

def registry(config):
    for company in config["companies"]:
        if company.get("enabled", True):
            yield {"company": company["name"], "type": company["type"],
                   "verified": company.get("verified", False),
                   "career_url": company.get("career_url"),
                   "reason": company.get("reason", ""),
                   "host": company.get("host")}

def extract_postings(blocks, *, strict=True):
    result = []
    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            types = node.get("@type", [])
            if types == "JobPosting" or isinstance(types, list) and "JobPosting" in types:
                if node.get("title"):
                    result.append(node)
            visit(node.get("@graph"))
    for block in blocks:
        try:
            visit(json.loads(block, strict=strict))
        except (ValueError, TypeError):
            continue
    return result

PROBE_AGENT = "job-feed-collector/1.0 (personal job search)"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_robots(origin, timeout=15, validate_url=None):
    robots = RobotFileParser()
    url = f"{origin}/robots.txt"
    initial = urlsplit(url)
    seen = set()
    opener = build_opener(NoRedirect())
    for _ in range(5):
        if url in seen:
            raise OSError("robots.txt redirect loop")
        seen.add(url)
        if validate_url:
            validate_url(url)
        request = Request(url, headers={"User-Agent": PROBE_AGENT})
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read(512_001).decode("utf-8", errors="replace")
                if len(body.encode("utf-8")) > 512_000 or re.search(r"<html\b|<!doctype\s+html", body, re.I):
                    raise OSError("robots.txt returned HTML or exceeded size limit")
                robots.parse(body.splitlines())
                return robots
        except HTTPError as error:
            with error:
                if error.code in (404, 410):
                    robots.parse([])
                    return robots
                if error.code not in (301, 302, 303, 307, 308) or not error.headers.get("Location"):
                    raise
                target = urljoin(url, error.headers["Location"])
                parts = urlsplit(target)
                # Allow the employer's canonical www spelling, never unrelated hosts,
                # login/home redirects, credentials, or a downgrade to plain HTTP.
                if (parts.scheme != "https" or parts.username or parts.password
                        or parts.port != initial.port or parts.path != "/robots.txt"
                        or (parts.hostname or "").removeprefix("www.") != (initial.hostname or "").removeprefix("www.")):
                    raise OSError("robots.txt redirected outside its canonical policy URL") from error
                url = target
    raise OSError("robots.txt redirect limit reached")


def probe(url, endpoint=None, *, validate_url=None):
    from playwright.sync_api import Error, sync_playwright

    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Expected reviewed HTTPS career URL")
    if validate_url:
        validate_url(url)
    origin = f"https://{parts.netloc}"
    robots = read_robots(origin, validate_url=validate_url)
    if not robots.can_fetch(PROBE_AGENT, url):
        return {"state": "restricted"}
    if validate_url and robots.crawl_delay(PROBE_AGENT):
        return {"state": "restricted"}
    redirect = None

    def route_request(route):
        nonlocal redirect
        target = urlsplit(route.request.url)
        if route.request.method not in {"GET", "HEAD"}:
            route.abort()
            return
        if (target.scheme, target.netloc) != (parts.scheme, parts.netloc):
            route.abort()
            return
        if not robots.can_fetch(PROBE_AGENT, route.request.url):
            route.abort()
            return
        try:
            response = route.fetch(max_redirects=0, timeout=15000)
        except Error:
            route.abort()
            return
        if 300 <= response.status < 400 and response.headers.get("location"):
            if route.request.is_navigation_request():
                redirect = response.headers["location"]
            route.abort()
            return
        route.fulfill(response=response)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(endpoint, timeout=15000) if endpoint else pw.chromium.launch()
        try:
            context = browser.new_context(user_agent=PROBE_AGENT, service_workers="block")
            context.route("**/*", route_request)
            page = context.new_page()
            public_json_responses = set()

            def observe(response):
                target = urlsplit(response.url)
                if (response.ok and response.request.method == "GET"
                        and (target.scheme, target.netloc) == (parts.scheme, parts.netloc)
                        and "json" in response.headers.get("content-type", "").lower()
                        and re.search(r"job|vacanc|position|requisition", target.path, re.I)):
                    public_json_responses.add(target._replace(query="", fragment="").geturl())

            page.on("response", observe)
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Error:
                if redirect is not None:
                    return {"state": "redirect_review", "url": redirect}
                raise
            if not response or response.status >= 400:
                return {"state": "blocked" if response and response.status in (403, 429) else "failed"}
            if urlsplit(page.url).hostname != parts.hostname:
                return {"state": "redirect_review", "url": page.url}
            if re.search(r"just a moment|verify you are human|access denied", page.title(), re.I):
                return {"state": "blocked"}
            page.wait_for_timeout(1500)
            blocks = page.locator('script[type="application/ld+json"]').all_text_contents()
            links = page.locator("a[href]").evaluate_all(
                "(els) => els.map(a => ({title: a.innerText.trim(), url: a.href}))")
            candidates = [a for a in links if a["title"] and urlsplit(a["url"]).scheme == "https"
                          and re.search(r"job|career|vacanc|position|requisition", urlsplit(a["url"]).path, re.I)]
            return {"state": "needs_validation", "postings": extract_postings(blocks),
                    "candidate_links": candidates[:200], "url": page.url,
                    "public_json_responses": sorted(public_json_responses)[:20]}
        finally:
            browser.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Operator-reviewed official career URL")
    parser.add_argument("--cdp", help="Local Obscura CDP endpoint; omit for Chromium")
    args = parser.parse_args()
    if args.url:
        print(json.dumps(probe(args.url, args.cdp), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(list(registry(json.loads(CONFIG.read_text(encoding="utf-8")))), indent=2))

if __name__ == "__main__":
    main()
