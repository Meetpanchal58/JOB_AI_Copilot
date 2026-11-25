"""Lever (jobs.lever.co). The posting page links to /apply, a single-page form with "Submit application"."""
from __future__ import annotations

from typing import Any

from playwright.async_api import Page

from backend.browser.action_executor import RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter
from backend.schemas.forms import FormField

NAMES = {"name": "full_name", "email": "email", "phone": "phone", "org": "current_employer",
         "location": "current_location", "urls[LinkedIn]": "linkedin", "urls[GitHub]": "github",
         "urls[Portfolio]": "portfolio", "urls[Other]": "portfolio", "resume": "resume"}


class LeverAdapter(BaseATSAdapter):
    name = "lever"

    async def detect(self, page: Page) -> bool:
        return await page.locator(".application-form, [data-qa='btn-apply'], .posting-page").count() > 0

    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        url = job["applyLink"].rstrip("/")
        await ex.goto(url if url.endswith("/apply") else url + "/apply")
        if not await page.locator(".application-form, form").count():
            await self.enter_application(page, ex)

    def annotate(self, fields: list[FormField]) -> None:
        for f in fields:
            if f.name in NAMES:
                f.category = NAMES[f.name]
