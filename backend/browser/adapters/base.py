"""BaseATSAdapter: the interface every hiring-system adapter implements, with generic default behaviour.

Adapters read pages and drive the RestrictedExecutor. None of them can submit: the final click is
only available to SubmissionGuard, which calls `find_submit_control` after verifying your approval.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Locator, Page

from backend.browser.action_executor import (
    APPLY_ENTRY_RX,
    NEXT_RX,
    ActionRefused,
    RestrictedExecutor,
    StaleField,
    is_submit_like,
)
from backend.browser.form_inspector import inspect_page
from backend.schemas.forms import AnswerProposal, FormField

CONFIRM_RX = re.compile(r"(thank you for (applying|your application|submitting)|application (has been |was )?"
                        r"(successfully )?(submitted|received)|we('ve| have) received your application|"
                        r"successfully applied|you have applied|application complete)", re.I)
REF_RX = re.compile(r"(application|reference|confirmation|candidate)\s*(id|number|no\.?|#|reference)\s*[:#]?\s*"
                    r"([A-Z0-9][A-Z0-9-]{3,30})", re.I)
LOGIN_RX = re.compile(r"\b(sign[- ]in|log[- ]in|login|create (an )?account|verify your email|enter (the )?(code|otp))\b",
                      re.I)
ALREADY_RX = re.compile(r"(you have already applied|already submitted an application|already applied for this)", re.I)
CLOSED_RX = re.compile(r"(no longer accepting applications|job (is )?(no longer|not) available|position has been "
                       r"filled|this job (has )?(expired|closed)|page (you are looking for )?(was )?not found)", re.I)
REVIEW_RX = re.compile(r"\b(review( your application)?|review and submit|summary)\b", re.I)


@dataclass
class FillResult:
    ref: str
    ok: bool
    error: str | None = None


class BaseATSAdapter:
    name = "generic"
    multi_page = False

    # ---------------------------------------------------------------- detection
    async def detect(self, page: Page) -> bool:
        return True

    # ---------------------------------------------------------------- opening
    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        await ex.goto(job["applyLink"])
        await self.enter_application(page, ex)

    async def enter_application(self, page: Page, ex: RestrictedExecutor) -> bool:
        """On a job-description page, click the Apply entry control (navigation, not submission)."""
        info = await inspect_page(page)
        if self._has_form(info):
            return False
        for n in info["nav"]:
            if APPLY_ENTRY_RX.match(n["text"]) and not n["disabled"]:
                try:
                    await ex.click_navigation(n["ref"], n["text"], allow_apply_entry=True)
                    await page.wait_for_timeout(400)
                    return True
                except ActionRefused:
                    continue
        links = page.locator("a:visible")
        for i in range(min(await links.count(), 200)):
            a = links.nth(i)
            t = re.sub(r"\s+", " ", (await a.inner_text()) or "").strip()
            if APPLY_ENTRY_RX.match(t):
                href = await a.get_attribute("href")
                if href:
                    from urllib.parse import urljoin

                    await ex.goto(urljoin(page.url, href))
                    return True
        return False

    @staticmethod
    def _has_form(info: dict[str, Any]) -> bool:
        fields = [f for f in info["fields"] if f.type not in ("password",)]
        return len(fields) >= 2

    # ---------------------------------------------------------------- inspection
    async def inspect_fields(self, page: Page, page_index: int = 0) -> dict[str, Any]:
        info = await inspect_page(page, page_index)
        self.annotate(info["fields"])
        return info

    def annotate(self, fields: list[FormField]) -> None:
        """Hook for platform-specific categories (e.g. Workday automation ids)."""

    # ---------------------------------------------------------------- filling
    async def fill_fields(self, page: Page, ex: RestrictedExecutor, fields: list[FormField],
                          answers: list[AnswerProposal]) -> list[FillResult]:
        by_ref = {f.ref: f for f in fields}
        results = []
        for a in answers:
            f = by_ref.get(a.ref)
            if f is None or a.status != "RESOLVED" or a.value is None or f.type == "file":
                continue
            if f.current_value and _same(f.current_value, a.value):
                results.append(FillResult(a.ref, True))
                continue
            try:
                await ex.fill(f, a.value)
                results.append(FillResult(a.ref, True))
            except ActionRefused as e:
                results.append(FillResult(a.ref, False, str(e)))
            except StaleField:
                results.append(FillResult(a.ref, False, "the field changed while filling; will re-check"))
            except Exception as e:  # timeouts etc: report, don't crash the whole page
                results.append(FillResult(a.ref, False, f"{type(e).__name__}: {str(e)[:160]}"))
        return results

    async def upload_resume(self, page: Page, ex: RestrictedExecutor, fields: list[FormField], path: str,
                            sha: str) -> bool:
        targets = [f for f in fields if f.type == "file" and f.category in (None, "resume")]
        if not targets:
            return False
        await ex.upload_resume(targets[0], path, sha)
        await page.wait_for_timeout(500)
        return True

    # ---------------------------------------------------------------- page state
    async def validate_page(self, page: Page, fields: list[FormField] | None = None) -> list[str]:
        info = await inspect_page(page)
        errors = list(dict.fromkeys(info["errors"]))
        for f in info["fields"]:
            if f.required and not f.current_value and f.type not in ("file",) and not _declaration(f):
                errors.append(f"Required field is empty: {f.label}")
        return errors

    def next_control(self, info: dict[str, Any]) -> dict[str, Any] | None:
        for n in info["nav"]:
            if not n["disabled"] and NEXT_RX.match(n["text"]) and not is_submit_like(n["text"]):
                return n
        return None

    async def has_next_page(self, page: Page, info: dict[str, Any] | None = None) -> bool:
        info = info or await inspect_page(page)
        return self.next_control(info) is not None and not await self.detect_review_page(page, info)

    async def navigate_next(self, page: Page, ex: RestrictedExecutor, info: dict[str, Any] | None = None) -> bool:
        info = info or await inspect_page(page)
        n = self.next_control(info)
        if not n:
            return False
        await ex.click_navigation(n["ref"], n["text"])
        await page.wait_for_timeout(500)
        return True

    def submit_candidates(self, info: dict[str, Any]) -> list[dict[str, Any]]:
        return [n for n in info["nav"] if is_submit_like(n["text"]) and not APPLY_ENTRY_RX.match(n["text"])
                or (n["type"] == "submit" and n["in_form"] and not NEXT_RX.match(n["text"]))]

    async def detect_review_page(self, page: Page, info: dict[str, Any] | None = None) -> bool:
        """A page is ready for review when a submit-like control is showing and no Next control is."""
        info = info or await inspect_page(page)
        if self.next_control(info):
            return False
        return bool(self.submit_candidates(info))

    async def detect_confirmation(self, page: Page) -> tuple[bool, str | None]:
        try:
            text = await page.locator("body").inner_text(timeout=3000)
        except Exception:
            return False, None
        if CONFIRM_RX.search(text):
            m = REF_RX.search(text)
            return True, m.group(3) if m else None
        return False, None

    async def detect_login(self, page: Page, info: dict[str, Any]) -> bool:
        if info.get("has_password"):
            return True
        fields = info["fields"]
        if any(f.sensitivity == "credential" for f in fields):
            return True
        return bool(LOGIN_RX.search(" ".join(info.get("headings", [])))) and len(fields) <= 4

    async def detect_status(self, page: Page, info: dict[str, Any]) -> str | None:
        text = info.get("text", "")
        if ALREADY_RX.search(text):
            return "ALREADY_APPLIED"
        if CLOSED_RX.search(text) and not self._has_form(info):
            return "JOB_CLOSED"
        return None

    async def prepare_page(self, page: Page, ex: RestrictedExecutor, profile: Any, info: dict[str, Any]) -> bool:
        """Hook to add repeating sections etc. Return True if the page changed and must be re-inspected."""
        return False

    async def find_submit_control(self, page: Page) -> tuple[Locator, str] | None:
        """Used ONLY by SubmissionGuard after approval checks."""
        info = await inspect_page(page)
        cands = self.submit_candidates(info)
        if len(cands) != 1:
            return None
        c = cands[0]
        return page.locator(f'[data-mrf-ref="{c["ref"]}"]'), c["text"]


def _declaration(f: FormField) -> bool:
    from backend.services.normalize import classify

    return f.sensitivity == "declaration" or classify(f.label)[1] == "declaration"


def _same(a: str, b: str) -> bool:
    na, nb = re.sub(r"\W+", "", (a or "").lower()), re.sub(r"\W+", "", (b or "").lower())
    return na == nb
