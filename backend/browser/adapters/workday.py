"""Workday (myworkdayjobs.com / myworkdaysite.com) adapter.

Uses Workday's data-automation-id attributes, which are shared across tenants, but never assumes two
tenants show the same questions: every page is inspected fresh and anything unrecognised goes through
the normal answer resolver (and to you if unresolved).

Flow: job page -> Apply -> Start Your Application (Apply Manually or Autofill with Resume) -> sign in
or create account (you, in the browser) -> My Information -> My Experience (repeating work and
education sections, resume upload) -> Application Questions -> Voluntary Disclosures -> Self Identify
-> Review (Submit is guarded).
"""
from __future__ import annotations

import re
from typing import Any

from playwright.async_api import Page

from backend.browser.action_executor import ADD_RX, ActionRefused, RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter
from backend.schemas.forms import FormField

AUTOMATION_CATEGORIES = {
    "legalnamesection_firstname": "first_name", "legalnamesection_lastname": "last_name",
    "legalnamesection_middlename": "middle_name", "preferrednamesection_firstname": "preferred_name",
    "email": "email", "phone-number": "phone", "phone-device-type": "phone_type",
    "country-phone-code": "phone_country_code", "phone-extension": None,
    "addresssection_addressline1": "address_line1", "addresssection_addressline2": "address_line2",
    "addresssection_city": "city", "addresssection_postalcode": "postal_code",
    "addresssection_countryregion": "state", "countrydropdown": "country", "source": "source",
    "sourcedropdown": "source", "previousworker": "previously_employed",
    "jobtitle": "work_title", "company": "work_company", "location": "work_location",
    "currentlyworkhere": "work_current", "roledescription": "work_description",
    "school": "edu_school", "degree": "edu_degree", "fieldofstudy": "edu_field", "gradeaverage": "edu_grade",
    "linkedinquestion": "linkedin", "website": "portfolio",
    "agreementcheckbox": "declaration", "termsandconditions": "declaration",
    "gender": "gender", "ethnicitydropdown": "ethnicity", "ethnicitymulti": "ethnicity",
    "veteranstatus": "veteran", "disabilitystatus": "disability", "hispanicorlatino": "ethnicity",
}
CONTAINER_DATES = {
    "formfield-startdate": "work_start", "formfield-enddate": "work_end",
    "formfield-firstyearattended": "edu_start", "formfield-lastyearattended": "edu_end",
}


class WorkdayAdapter(BaseATSAdapter):
    name = "workday"
    multi_page = True

    def __init__(self, mode: str = "manual"):
        self.mode = mode  # "manual" | "autofill" (Workday parses the uploaded resume; we then verify it)

    async def detect(self, page: Page) -> bool:
        return await page.locator('[data-automation-id]').count() > 0

    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        await ex.goto(job["applyLink"])
        apply_btn = page.locator('[data-automation-id="adventureButton"]:visible, '
                                 '[data-automation-id="applyButton"]:visible')
        if await apply_btn.count():
            info = await self.inspect_fields(page)
            ref = await apply_btn.first.get_attribute("data-mrf-ref")
            if ref:
                await ex.click_navigation(ref, "Apply", allow_apply_entry=True)
        choice = "autofillWithResume" if self.mode == "autofill" else "applyManually"
        btn = page.locator(f'[data-automation-id="{choice}"]')
        try:
            await btn.first.wait_for(state="visible", timeout=6000)
        except Exception:
            return  # tenant skipped the start dialog, or the sign-in page came first
        info = await self.inspect_fields(page)
        ref = await btn.first.get_attribute("data-mrf-ref")
        text = (await btn.first.inner_text()).strip() or "Apply Manually"
        if ref:
            await ex.click_navigation(ref, text, allow_apply_entry=True)
        del info

    def annotate(self, fields: list[FormField]) -> None:
        for f in fields:
            if f.sensitivity == "credential":
                continue
            aid = (f.automation_id or "").lower()
            cont = (f.container or "").lower()
            if aid in AUTOMATION_CATEGORIES and AUTOMATION_CATEGORIES[aid]:
                f.category = AUTOMATION_CATEGORIES[aid]
                if f.category == "declaration":
                    f.sensitivity = "declaration"
            elif cont.replace("formfield-", "") in AUTOMATION_CATEGORIES and \
                    AUTOMATION_CATEGORIES[cont.replace("formfield-", "")]:
                f.category = AUTOMATION_CATEGORIES[cont.replace("formfield-", "")]
            if cont in CONTAINER_DATES:
                part = "month" if "month" in aid else "year" if "year" in aid else "date"
                f.category = f"{CONTAINER_DATES[cont]}_{part}"

    def next_control(self, info: dict[str, Any]) -> dict[str, Any] | None:
        for n in info["nav"]:
            if n.get("automation_id") == "bottom-navigation-next-button" and not n["disabled"]:
                if re.match(r"^(save and continue|next|continue)", n["text"], re.I):
                    return n
                return None  # on the review page the same button reads "Submit"
        return super().next_control(info)

    async def detect_review_page(self, page: Page, info: dict[str, Any] | None = None) -> bool:
        info = info or await self.inspect_fields(page)
        step = " ".join(info.get("headings", []))
        btn = next((n for n in info["nav"] if n.get("automation_id") == "bottom-navigation-next-button"), None)
        if btn and re.match(r"^submit", btn["text"], re.I):
            return True
        return bool(re.search(r"\breview\b", step, re.I)) and self.next_control(info) is None

    def submit_candidates(self, info: dict[str, Any]) -> list[dict[str, Any]]:
        wd = [n for n in info["nav"] if n.get("automation_id") == "bottom-navigation-next-button"
              and re.match(r"^submit", n["text"], re.I)]
        return wd or super().submit_candidates(info)

    async def detect_login(self, page: Page, info: dict[str, Any]) -> bool:
        if await page.locator('[data-automation-id="signInContent"]:visible, '
                              '[data-automation-id="createAccountContent"]:visible, '
                              '[data-automation-id="verificationCode"]:visible').count():
            return True
        return await super().detect_login(page, info)

    async def prepare_page(self, page: Page, ex: RestrictedExecutor, profile: Any, info: dict[str, Any]) -> bool:
        """Add Work Experience / Education panels until they match your verified history."""
        changed = False
        for section_sel, wanted, panel_sel in (
            ('[data-automation-id="workExperienceSection"]', len(getattr(profile, "employment", []) or []),
             '[data-automation-id^="workExperience-"]'),
            ('[data-automation-id="educationSection"]', len(getattr(profile, "education", []) or []),
             '[data-automation-id^="education-"]'),
        ):
            section = page.locator(section_sel)
            if not await section.count() or wanted == 0:
                continue
            for _ in range(5):
                have = await section.locator(panel_sel).count()
                if have >= wanted:
                    break
                add = section.locator('button:visible, [role="button"]:visible').filter(has_text=ADD_RX)
                if not await add.count():
                    break
                ref = await add.first.get_attribute("data-mrf-ref")
                if not ref:
                    await self.inspect_fields(page)
                    ref = await add.first.get_attribute("data-mrf-ref")
                try:
                    await ex.click_add_section(ref or "")
                except ActionRefused:
                    break
                await page.wait_for_timeout(300)
                changed = True
        return changed

    async def detect_confirmation(self, page: Page) -> tuple[bool, str | None]:
        ok, ref = await super().detect_confirmation(page)
        if ok:
            return ok, ref
        if await page.locator('[data-automation-id="applicationSubmittedConfirmation"], '
                              '[data-automation-id="congratulationsPopup"]').count():
            return True, None
        return False, None
