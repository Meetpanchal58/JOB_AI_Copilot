"""Persistent, visible Chromium session shared by all applications (one active application at a time).

Live browser objects stay here, never in LangGraph checkpoints; the graph refers to a page by its
session id. If the server restarts, the session id no longer resolves and the graph re-opens the
application from its saved state.
"""
from __future__ import annotations

import asyncio
import logging
import uuid

from playwright.async_api import BrowserContext, Page, Playwright, Route, async_playwright

from backend.config import get_settings
from backend.security.url_policy import URLPolicy

log = logging.getLogger(__name__)


class BrowserManager:
    def __init__(self) -> None:
        self._pw: Playwright | None = None
        self._ctx: BrowserContext | None = None
        self._pages: dict[str, Page] = {}
        self._policies: dict[str, URLPolicy] = {}
        self._guard_on: dict[str, bool] = {}
        self._lock = asyncio.Lock()

    async def _context(self) -> BrowserContext:
        async with self._lock:
            if self._ctx is not None:
                try:
                    _ = self._ctx.pages  # raises if the browser was closed by the user
                    if self._ctx.browser is None or self._ctx.browser.is_connected():
                        return self._ctx
                except Exception:
                    pass
                self._ctx = None
            s = get_settings()
            s.ensure_dirs()
            if self._pw is None:
                self._pw = await async_playwright().start()
            kw: dict = {"user_data_dir": str(s.path(s.browser_profile_dir)), "headless": s.browser_headless,
                        "accept_downloads": False, "viewport": {"width": 1280, "height": 900},
                        "args": ["--disable-blink-features=AutomationControlled"] if not s.browser_headless else []}
            if s.browser_executable:
                kw["executable_path"] = s.browser_executable
            elif s.browser_channel:
                kw["channel"] = s.browser_channel
            self._ctx = await self._pw.chromium.launch_persistent_context(**kw)
            self._ctx.set_default_timeout(s.action_timeout_ms)
            self._ctx.on("close", lambda _c: self._forget_all())
            return self._ctx

    def _forget_all(self) -> None:
        self._ctx = None
        self._pages.clear()

    def _forget(self, sid: str) -> None:
        self._pages.pop(sid, None)

    async def open_session(self, policy: URLPolicy) -> str:
        ctx = await self._context()
        page = await ctx.new_page()
        sid = uuid.uuid4().hex[:12]
        self._pages[sid], self._policies[sid], self._guard_on[sid] = page, policy, True

        async def guard(route: Route) -> None:
            req = route.request
            if self._guard_on.get(sid) and req.is_navigation_request() and req.frame == page.main_frame \
                    and not policy.is_allowed(req.url):
                log.warning("blocked navigation to an unapproved site")
                await route.abort("blockedbyclient")
                return
            await route.continue_()

        await page.route("**/*", guard)
        page.on("close", lambda _p: self._forget(sid))
        return sid

    def page(self, sid: str | None) -> Page | None:
        if not sid:
            return None
        p = self._pages.get(sid)
        if p is None or p.is_closed():
            return None
        return p

    def set_guard(self, sid: str | None, on: bool) -> None:
        """Turn the navigation guard off while you sign in yourself (SSO may use other domains)."""
        if sid:
            self._guard_on[sid] = on

    async def close_session(self, sid: str | None) -> None:
        p = self._pages.pop(sid or "", None)
        if p and not p.is_closed():
            try:
                await p.close()
            except Exception:
                pass

    async def screenshot(self, sid: str, name: str) -> str | None:
        p = self.page(sid)
        if not p:
            return None
        out = get_settings().screenshots_dir / f"{name}.png"
        try:
            await p.screenshot(path=str(out), full_page=False)
            return str(out)
        except Exception:
            return None

    async def shutdown(self) -> None:
        for sid in list(self._pages):
            await self.close_session(sid)
        if self._ctx:
            try:
                await self._ctx.close()
            except Exception:
                pass
        if self._pw:
            await self._pw.stop()
        self._ctx, self._pw = None, None


manager = BrowserManager()
