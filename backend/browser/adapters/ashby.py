"""Ashby (jobs.ashbyhq.com). The posting has an Application tab with a single React form."""
from __future__ import annotations

from typing import Any

from playwright.async_api import Page

from backend.browser.action_executor import RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter


class AshbyAdapter(BaseATSAdapter):
    name = "ashby"

    async def detect(self, page: Page) -> bool:
        return await page.locator('[class*="ashby-application-form"], [data-ashby]').count() > 0

    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        url = job["applyLink"].rstrip("/")
        await ex.goto(url if url.endswith("/application") else url + "/application")
        if not await page.locator("form").count():
            await self.enter_application(page, ex)
