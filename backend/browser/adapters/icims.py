"""iCIMS portals. The application usually runs inside an iframe on *.icims.com after an email/login step.

Forms inside cross-origin iframes are not inspected by this version: the workflow opens the iframe's
own URL (same hiring system) when it can, otherwise it switches to assisted manual mode.
"""
from __future__ import annotations

from typing import Any

from playwright.async_api import Page

from backend.browser.action_executor import RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter


class ICIMSAdapter(BaseATSAdapter):
    name = "icims"
    multi_page = True

    async def open_application(self, page: Page, job: dict[str, Any], ex: RestrictedExecutor) -> None:
        await ex.goto(job["applyLink"])
        frame = page.locator("#icims_content_iframe")
        if await frame.count():
            src = await frame.get_attribute("src")
            if src and ex.policy.is_allowed(src):
                await ex.goto(src)
        await self.enter_application(page, ex)
