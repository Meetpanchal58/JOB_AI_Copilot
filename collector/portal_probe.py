"""Read-only browser discovery probe; does not publish unverified jobs."""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

CONFIG = Path(__file__).with_name("ats_config.json")

def retired_names(config):
    names = {name.casefold() for name in config.get("retired_companies", [])}
    names.update(row["name"].casefold() for row in config["companies"] if row.get("retired"))
    return names


def registry(config):
    retired = retired_names(config)
    for company in config["companies"]:
        if company.get("enabled", True) and company["name"].casefold() not in retired:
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


def robots_path(value):
    """Normalize percent escapes without decoding reserved path delimiters."""
    def escape(match):
        byte = int(match[1], 16)
        char = chr(byte)
        return char if byte < 128 and (char.isalnum() or char in "-._~") else f"%{byte:02X}"

    return re.sub(r"%([\da-fA-F]{2})", escape, quote(value, safe="/?:@!$&'()*+,;=-._~%[]"))


def robots_matches(pattern, path):
    anchored = pattern.endswith("$")
    first, *rest = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(first):
        return False
    if not rest:
        return not anchored or path == first
    remainder = path[len(first):]
    if anchored:
        last = rest.pop()
        if not remainder.endswith(last):
            return False
        if last:
            remainder = remainder[:-len(last)]
    for chunk in rest:
        index = remainder.find(chunk)
        if index == -1:
            return False
        remainder = remainder[index + len(chunk):]
    return True


class PathRobotParser(RobotFileParser):
    """Use the most specific applicable path rule, including wildcards and end anchors."""

    def parse(self, lines):
        self.modified()
        self.groups = []
        self.sitemaps = []
        agents, rules, delay, has_rules = [], [], None, False
        for line in lines:
            name, _, value = line.split("#", 1)[0].partition(":")
            name, value = name.strip().casefold(), value.strip()
            if name == "sitemap" and value:
                self.sitemaps.append(value)
            elif name == "user-agent" and value:
                if has_rules:
                    self.groups.append((agents, rules, delay))
                    agents, rules, delay, has_rules = [], [], None, False
                agents.append(value.casefold())
            elif agents and name in {"allow", "disallow", "crawl-delay"}:
                has_rules = True
                if name == "crawl-delay" and value.isascii() and value.isdigit() and len(value) <= 8:
                    delay = max(delay or 0, int(value))
                elif name != "crawl-delay" and value:
                    pattern = robots_path(value)
                    length = len(pattern.replace("*", "").removesuffix("$"))
                    rules.append((length, name == "allow", pattern))
        if agents:
            self.groups.append((agents, rules, delay))

    def _matching(self, agent):
        product = agent.split("/", 1)[0].casefold()
        groups = [(rules, delay) for agents, rules, delay in self.groups if product in agents]
        return groups or [(rules, delay) for agents, rules, delay in self.groups if "*" in agents]

    def can_fetch(self, useragent, url):
        parts = urlsplit(url)
        path = robots_path((parts.path or "/") + ("?" + parts.query if parts.query else ""))
        matches = ((length, allow) for rules, _ in self._matching(useragent)
                   for length, allow, pattern in rules if robots_matches(pattern, path))
        return max(matches, default=(0, True))[1]

    def crawl_delay(self, useragent):
        return max((delay for _, delay in self._matching(useragent) if delay is not None), default=None)


def sitemap_links(body):
    """Read only sitemap index and URL inventory elements."""
    if re.search(r"<!\s*(?:doctype|entity)", body, re.I):
        raise ValueError("Sitemap contains a prohibited XML declaration")
    root = ElementTree.fromstring(body)
    kind = root.tag.rsplit("}", 1)[-1]
    if kind not in {"sitemapindex", "urlset"}:
        raise ValueError("Unsupported sitemap format")
    entry = "sitemap" if kind == "sitemapindex" else "url"
    return kind, [node.text.strip() for node in root.findall(f"./{{*}}{entry}/{{*}}loc") if node.text]


def parse_robots(body):
    robots = PathRobotParser()
    robots.parse(body.splitlines())
    return robots


def read_robots(origin, timeout=15, validate_url=None, on_policy=None):
    """Fetch and parse an origin's robots.txt. ``on_policy`` receives the accepted policy text ("" when absent)."""
    robots = PathRobotParser()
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
        # Some career-site gateways answer a request without Accept with HTTP 406.
        request = Request(url, headers={"User-Agent": PROBE_AGENT, "Accept": "text/plain, */*;q=0.8"})
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read(512_001).decode("utf-8-sig", errors="replace")
                if len(body.encode("utf-8")) > 512_000 or re.search(r"<html\b|<!doctype\s+html", body, re.I):
                    raise OSError("robots.txt returned HTML or exceeded size limit")
                if body.lstrip().casefold().startswith(("{", "[", "<", "access denied", "unauthorized", "forbidden")):
                    raise OSError("robots.txt returned a non-policy response")
                robots.parse(body.splitlines())
                if on_policy:
                    on_policy(body)
                return robots
        except HTTPError as error:
            with error:
                if error.code in (404, 410):
                    robots.parse([])
                    if on_policy:
                        on_policy("")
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

def audit_pending(config, workers):
    """Check every enabled pending careers URL without publishing jobs."""
    try:
        from .collector import Blocked, RobotsPolicy, http
    except ImportError:  # Direct probe script invocation
        from collector import Blocked, RobotsPolicy, http

    origins = {}
    rows = [row for row in registry(config) if row["type"] == "none"]
    for row in rows:
        url = urlsplit(row["career_url"] or "")
        if url.scheme == "https" and url.hostname and not (url.username or url.password):
            origins.setdefault(url.netloc, []).append(row)
        else:
            row["probe"] = {"state": "missing_url"}

    def audit_origin(companies):
        opener = build_opener(RobotsPolicy(), NoRedirect())
        for row in companies:
            try:
                status, page = http(row["career_url"], accept="text/html", opener=opener,
                                    timeout=10, max_bytes=4_000_000)
                result = {"state": "http_response", "status": status}
                if status == 200:
                    blocks = re.findall(r"""<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",
                                        page, re.I | re.S)
                    result["embedded_job_postings"] = len(extract_postings(blocks, strict=False))
            except Blocked as error:
                result = {"state": "restricted", "error": str(error)}
            except (OSError, RuntimeError, ValueError) as error:
                result = {"state": "failed", "error": str(error)}
            row["probe"] = result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(audit_origin, origins.values()))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--url", help="Operator-reviewed official career URL")
    mode.add_argument("--pending", action="store_true", help="Check all enabled pending career URLs")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent career hosts for --pending")
    parser.add_argument("--cdp", help="Local Obscura CDP endpoint; omit for Chromium")
    args = parser.parse_args()
    if args.url:
        print(json.dumps(probe(args.url, args.cdp), ensure_ascii=False, indent=2))
    else:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        if args.workers < 1:
            parser.error("--workers must be at least 1")
        rows = audit_pending(config, args.workers) if args.pending else list(registry(config))
        print(json.dumps(rows, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
