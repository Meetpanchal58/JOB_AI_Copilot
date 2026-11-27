"""Read-only browser discovery probe; does not publish unverified jobs."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

CONFIG = Path(__file__).with_name("ats_config.json")

def registry(config):
    for company in config["companies"]:
        if company.get("enabled", True):
            yield {"company": company["name"], "type": company["type"],
                   "verified": company.get("verified", False),
                   "career_url": company.get("career_url"),
                   "reason": company.get("reason", ""),
                   "host": company.get("host")}

def extract_postings(blocks):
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
            visit(json.loads(block))
        except (ValueError, TypeError):
            continue
    return result

def probe(url, endpoint=None):
    # Only operator-reviewed HTTPS URLs; no automated challenge solving.
    from playwright.sync_api import sync_playwright
    from urllib.robotparser import RobotFileParser
    from urllib.request import urlopen
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Expected reviewed HTTPS career URL")
    robots = RobotFileParser()
    with urlopen(f"https://{parts.netloc}/robots.txt", timeout=15) as response:
        robots.parse(response.read().decode("utf-8", errors="replace").splitlines())
    if not robots.can_fetch("*", url):
        return {"state": "restricted"}
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(endpoint, timeout=15000) if endpoint else pw.chromium.launch()
        try:
            context = browser.new_context()
            page = context.new_page()
            response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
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
                    "candidate_links": candidates[:200], "url": page.url}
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
