"""The restricted action executor: the only code that changes a page during form filling.

Allowed: approved-URL navigation, filling inspected fields, choosing listed options, uploading the
reviewed resume, clicking verified navigation controls, scrolling and waiting. It refuses anything
that looks like a submit button, refuses declaration and credential fields, executes no
LLM-generated JavaScript, and stops when the action budget is spent. Final submission lives in
submission_guard.py, not here.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import NoReturn

from playwright.async_api import Error as PWError
from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PWTimeout

from backend.config import get_settings
from backend.schemas.forms import FormField
from backend.security.url_policy import URLNotAllowed, URLPolicy
from backend.services.normalize import checkbox_checked, match_option
from backend.services.resume_service import is_allowed_upload

log = logging.getLogger(__name__)

SUBMIT_RX = re.compile(r"\b(submit|send( my)? application|apply( now)?$|finish|complete application|confirm and apply|"
                       r"place application|submit application)\b", re.I)
NEXT_RX = re.compile(r"^(next|continue|save (and|&) continue|next step|proceed|save and next|review|continue to "
                     r"review|go to review)\b", re.I)
APPLY_ENTRY_RX = re.compile(r"^(apply|apply now|apply for this (?:job|position|role)|apply for job|i'?m interested|"
                            r"apply manually|start (?:your )?application|apply to job|easy apply)[.!]?$", re.I)


ADD_RX = re.compile(r"^(add|add another|add more|\+ ?add)( (work )?experience| education| another)?$", re.I)


class ActionRefused(Exception):
    """The executor refused an action because it is not on the permitted list."""


class ActionBudgetExceeded(Exception):
    pass


class StaleField(Exception):
    pass


@dataclass
class ExecutorStats:
    actions: int = 0
    refusals: list[str] = field(default_factory=list)
    retries: int = 0


def is_submit_like(text: str) -> bool:
    t = (text or "").strip()
    return bool(SUBMIT_RX.search(t))


class RestrictedExecutor:
    def __init__(self, page: Page, policy: URLPolicy, *, max_actions: int | None = None):
        s = get_settings()
        self.page, self.policy = page, policy
        self.max_actions = max_actions or s.max_browser_actions
        self.timeout = s.action_timeout_ms
        self.nav_timeout = s.navigation_timeout_ms
        self.retries = s.max_retries
        self.stats = ExecutorStats()

    # ------------------------------------------------------------ helpers
    def _tick(self, what: str) -> None:
        self.stats.actions += 1
        if self.stats.actions > self.max_actions:
            raise ActionBudgetExceeded(f"browser action limit reached ({self.max_actions}) at {what}")

    def _refuse(self, why: str) -> NoReturn:
        self.stats.refusals.append(why)
        raise ActionRefused(why)

    def loc(self, ref: str) -> Locator:
        if not re.fullmatch(r"f\d+-[a-z0-9]{1,8}", ref or ""):
            self._refuse(f"invalid element reference {ref!r}")
        return self.page.locator(f'[data-mrf-ref="{ref}"]')

    async def _with_retry(self, what: str, fn):
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                return await fn()
            except PWTimeout as e:
                last = e
                self.stats.retries += 1
                await asyncio.sleep(0.3 * (attempt + 1))
            except PWError as e:
                if "detached" in str(e).lower() or "not attached" in str(e).lower():
                    raise StaleField(what) from e
                last = e
                self.stats.retries += 1
                await asyncio.sleep(0.3 * (attempt + 1))
        raise last or RuntimeError(what)

    def check_url(self) -> None:
        if not self.policy.is_allowed(self.page.url):
            raise URLNotAllowed(f"the page moved to an unapproved site ({self.page.url[:80]})")

    # ------------------------------------------------------------ permitted actions
    async def goto(self, url: str) -> None:
        self.policy.require(url)
        self._tick("goto")
        await self.page.goto(url, wait_until="domcontentloaded", timeout=self.nav_timeout)
        self.check_url()

    async def fill(self, f: FormField, value: str) -> None:
        if f.sensitivity in ("declaration", "credential") or f.type in ("password",):
            self._refuse(f"{f.label!r} is a {f.sensitivity} field and is never filled automatically")
        if f.type in ("select", "multiselect"):
            return await self.select(f, value)
        if f.type == "combobox":
            return await self.choose_combobox(f, value)
        if f.type == "radio":
            return await self.choose_radio(f, value)
        if f.type == "checkbox":
            return await self.set_checkbox(f, value)
        if f.type == "file":
            self._refuse("file inputs are handled by upload_resume only")
        self._tick(f"fill {f.ref}")
        loc = self.loc(f.ref)

        async def go():
            await loc.scroll_into_view_if_needed(timeout=self.timeout)
            await loc.fill(str(value), timeout=self.timeout)
            if f.type == "date" or (f.automation_id or "").lower().endswith(("month-input", "year-input")):
                await loc.press("Tab")
        await self._with_retry(f"fill {f.label}", go)

    async def select(self, f: FormField, value: str) -> None:
        opt = match_option(value, f.options) if f.options else value
        if opt is None:
            self._refuse(f"{value!r} is not one of the options for {f.label!r}")
        self._tick(f"select {f.ref}")
        loc = self.loc(f.ref)
        await self._with_retry(f"select {f.label}", lambda: loc.select_option(label=opt, timeout=self.timeout))

    async def choose_radio(self, f: FormField, value: str) -> None:
        opt = match_option(value, f.options)
        if opt is None:
            self._refuse(f"{value!r} is not one of the options for {f.label!r}")
        idx = [o.label for o in f.options].index(opt)
        ref = f.group_refs[idx] if idx < len(f.group_refs) else f.ref
        self._tick(f"radio {ref}")
        loc = self.loc(ref)
        await self._with_retry(f"choose {f.label}", lambda: loc.check(timeout=self.timeout, force=True))

    async def set_checkbox(self, f: FormField, value: str, *, privileged: bool = False) -> None:
        if f.sensitivity == "declaration" and not privileged:
            self._refuse(f"{f.label!r} is a declaration: only you can accept it")
        if f.options and f.group_refs:  # checkbox group: value is a comma list of option labels
            wanted = {match_option(v.strip(), f.options) for v in str(value).split(",")} - {None}
            for o, ref in zip(f.options, f.group_refs, strict=False):
                self._tick(f"checkbox {ref}")
                loc = self.loc(ref)
                if o.label in wanted:
                    await self._with_retry("check", lambda loc=loc: loc.check(timeout=self.timeout, force=True))
            return
        on = checkbox_checked(str(value))
        self._tick(f"checkbox {f.ref}")
        loc = self.loc(f.ref)
        if on:
            await self._with_retry("check", lambda: loc.check(timeout=self.timeout, force=True))
        else:
            await self._with_retry("uncheck", lambda: loc.uncheck(timeout=self.timeout, force=True))

    async def choose_combobox(self, f: FormField, value: str) -> None:
        """Custom dropdowns (Workday buttons, React selects, autocompletes): open, type if searchable,
        then click the option whose text matches. Never picks an option that doesn't match."""
        self._tick(f"open {f.ref}")
        loc = self.loc(f.ref)
        await loc.scroll_into_view_if_needed(timeout=self.timeout)
        tag = await loc.evaluate("e => e.tagName")
        if tag in ("INPUT",):
            await loc.click(timeout=self.timeout)
            await loc.fill("", timeout=self.timeout)
            await loc.type(str(value)[:60], delay=20, timeout=self.timeout)
        else:
            await loc.click(timeout=self.timeout)
            search = self.page.locator('[data-automation-id="searchBox"]:visible, [role="listbox"] input:visible')
            if await search.count():
                await search.first.fill(str(value)[:60])
                await search.first.press("Enter")
        options = self.page.locator('[role="option"]:visible, [data-automation-id="promptOption"]:visible')
        try:
            await options.first.wait_for(state="visible", timeout=self.timeout)
        except PWTimeout:
            self._refuse(f"no options appeared for {f.label!r}")
        texts = [t.strip() for t in await options.all_inner_texts()]
        from backend.schemas.forms import FieldOption

        opt = match_option(value, [FieldOption(label=t) for t in texts if t])
        if opt is None:
            await self.page.keyboard.press("Escape")
            self._refuse(f"{value!r} did not match any option for {f.label!r} ({', '.join(texts[:6])})")
        self._tick(f"option {f.ref}")
        await options.nth(texts.index(opt)).click(timeout=self.timeout)

    async def upload_resume(self, f: FormField, path: str, expected_sha: str) -> None:
        if f.type != "file":
            self._refuse("upload target is not a file input")
        if not is_allowed_upload(path, expected_sha):
            self._refuse("only the reviewed resume from private/generated_resumes can be uploaded")
        self._tick(f"upload {f.ref}")
        loc = self.loc(f.ref)
        await self._with_retry("upload resume", lambda: loc.set_input_files(path, timeout=self.timeout))

    async def click_navigation(self, ref: str, text: str, *, allow_apply_entry: bool = False) -> None:
        """Click a Next/Continue (or, on a job page, Apply-entry) control. Anything submit-like is refused."""
        loc = self.loc(ref)
        live_text = re.sub(r"\s+", " ", (await loc.inner_text(timeout=self.timeout) or
                                         await loc.get_attribute("value") or
                                         await loc.get_attribute("aria-label") or "")).strip()
        if not live_text:
            self._refuse(f"No readable label for proposed {text!r} navigation")
        if allow_apply_entry and APPLY_ENTRY_RX.match(live_text) and await loc.evaluate(
                "el => Boolean(el.form && el.type === 'submit')"):
            self._refuse(f"{live_text!r} belongs to a form submit control and needs your approval")
        if is_submit_like(live_text) and not (allow_apply_entry and APPLY_ENTRY_RX.match(live_text)):
            self._refuse(f"{live_text!r} could submit the application: that needs your approval")
        if not (NEXT_RX.match(live_text) or (allow_apply_entry and APPLY_ENTRY_RX.match(live_text))):
            self._refuse(f"{live_text!r} is not a recognised navigation control")
        href = await loc.get_attribute("href")
        if href and not href.startswith(("#", "javascript:")):
            from urllib.parse import urljoin

            self.policy.require(urljoin(self.page.url, href))
        self._tick(f"click {ref}")
        await self._with_retry(f"click {live_text}", lambda: loc.click(timeout=self.timeout))
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=self.nav_timeout)
        except PWTimeout:
            pass
        self.check_url()

    async def click_add_section(self, ref: str) -> None:
        """Click an 'Add' control that opens another repeating section (work experience, education)."""
        loc = self.loc(ref)
        text = re.sub(r"\s+", " ", await loc.inner_text(timeout=self.timeout) or "").strip()
        if not ADD_RX.match(text):
            self._refuse(f"{text!r} is not an add-section control")
        self._tick(f"add {ref}")
        await self._with_retry("add section", lambda: loc.click(timeout=self.timeout))

    async def scroll(self, dy: int = 600) -> None:
        self._tick("scroll")
        await self.page.mouse.wheel(0, max(-3000, min(3000, dy)))

    async def wait(self, ms: int = 500) -> None:
        self._tick("wait")
        await self.page.wait_for_timeout(max(0, min(ms, 5000)))
