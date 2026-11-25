"""Greenhouse (boards.greenhouse.io, job-boards.greenhouse.io, and embedded #grnhse_app boards).

Single-page form: personal details, resume/cover letter, custom questions, demographic questions
(optional, never answered for you unless saved), then "Submit application" (guarded).
"""
from __future__ import annotations

import re
from typing import Any

from playwright.async_api import Page

from backend.browser.action_executor import RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter
from backend.schemas.forms import FormField

IDS = {"first_name": "first_name", "last_name": "last_name", "email": "email", "phone": "phone",
       "job_application[first_name]": "first_name", "job_application[last_name]": "last_name",
       "job_application[email]": "email", "job_application[phone]": "phone", "candidate-location": "current_location",
       "job_application[location]": "current_location"}


class GreenhouseAdapter(BaseATSAdapter):
    name = "greenhouse"

    async def detect(self, page: Page) -> bool:
        return await page.locator("#application_form, form#application-form, #grnhse_app").count() > 0

    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        await ex.goto(job["applyLink"])
        if not await page.locator("#application_form, form#application-form").count():
            await self.enter_application(page, ex)
        form = page.locator("#application_form, form#application-form")
        if await form.count():
            await form.first.scroll_into_view_if_needed()

    def annotate(self, fields: list[FormField]) -> None:
        for f in fields:
            if f.name in IDS:
                f.category = IDS[f.name]
            if f.type == "file" and re.search(r"cover", (f.name or "") + f.label, re.I):
                f.category = "cover_letter"
