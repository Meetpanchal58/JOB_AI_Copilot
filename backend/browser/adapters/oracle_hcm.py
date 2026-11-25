"""Oracle Recruiting Cloud (*.oraclecloud.com CandidateExperience).

Apply asks for your email first and usually sends a one-time code: the workflow pauses so you can
enter it in the browser. Then a multi-step flow with Next and a guarded Submit.
"""
from __future__ import annotations

from typing import Any

from playwright.async_api import Page

from backend.browser.adapters.base import BaseATSAdapter


class OracleHCMAdapter(BaseATSAdapter):
    name = "oracle_hcm"
    multi_page = True

    async def detect_login(self, page: Page, info: dict[str, Any]) -> bool:
        if await page.locator('input[autocomplete="one-time-code"]:visible, [id*="pin-code"]:visible').count():
            return True
        return await super().detect_login(page, info)
