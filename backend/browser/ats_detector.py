"""Work out which hiring system a page belongs to: hostname first, then collector metadata, then DOM markers."""
from __future__ import annotations

import re

from playwright.async_api import Page

HOST_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("workday", re.compile(r"(myworkdayjobs|myworkdaysite|myworkday)\.com$")),
    ("greenhouse", re.compile(r"(^|\.)greenhouse\.io$")),
    ("lever", re.compile(r"(^|\.)lever\.co$")),
    ("ashby", re.compile(r"(^|\.)ashbyhq\.com$")),
    ("smartrecruiters", re.compile(r"(^|\.)smartrecruiters\.com$")),
    ("oracle_hcm", re.compile(r"\.oraclecloud\.com$")),
    ("successfactors", re.compile(r"(successfactors\.(com|eu)|sapsf\.(com|eu))$")),
    ("icims", re.compile(r"(^|\.)icims\.com$")),
    ("eightfold", re.compile(r"(^|\.)eightfold\.ai$")),
]

DOM_MARKERS: list[tuple[str, str]] = [
    ("workday", '[data-automation-id="jobPostingHeader"], [data-automation-id="applyManually"], '
                '[data-automation-id="bottom-navigation-next-button"], [data-automation-id="adventureButton"], '
                '[data-automation-id="signInContent"], [data-automation-id="progressBar"]'),
    ("greenhouse", '#application_form, #application-form[data-greenhouse], form#application-form'),
    ("lever", '.application-form .application-question, form[action*="lever.co"], [data-qa="btn-apply"]'),
    ("ashby", '[class*="ashby-application-form"], [data-ashby]'),
    ("smartrecruiters", 'oc-oneclick-form, [data-test="job-apply-button"], spl-button'),
    ("oracle_hcm", '[data-qa="applyNowButton"], cx-apply-flow'),
    ("successfactors", '#career_ns, .jobTitle-link'),
    ("icims", '#icims_content_iframe, .iCIMS_MainWrapper'),
    ("eightfold", '[class*="pcs-"] , #pcs-body-container'),
]


def detect_from_host(host: str) -> str | None:
    host = (host or "").lower()
    for name, rx in HOST_RULES:
        if rx.search(host):
            return name
    return None


async def detect_from_dom(page: Page) -> str | None:
    for name, sel in DOM_MARKERS:
        try:
            if await page.locator(sel).count():
                return name
        except Exception:
            continue
    return None


async def detect(page: Page, hint: str | None = None) -> tuple[str, str]:
    """Return (ats, how). `how` explains the evidence used."""
    from urllib.parse import urlsplit

    h = detect_from_host(urlsplit(page.url).hostname or "")
    if h:
        return h, "hostname"
    d = await detect_from_dom(page)
    if d:
        return d, "page markers"
    if hint and hint != "generic":
        return hint, "collector metadata"
    return "generic", "no known hiring-system markers"
