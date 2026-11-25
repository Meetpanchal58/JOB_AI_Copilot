"""The restricted submitter: the only code path that can click a submit control.

Before clicking it independently verifies that:
  1. an explicit approval exists for this application, unused and not invalidated (single use),
  2. the application snapshot (answers, resume hash, destination, declarations) still hashes to what you approved,
  3. live form values on the page still match the approved answers,
  4. the resume file on disk still has the approved hash,
  5. the page is on the approved destination domain,
  6. no previous submission attempt exists for this application,
  7. mandatory fields are complete,
  8. exactly one submit control is present.
Declarations are ticked only if you confirmed them in the approval. After the click it looks for a
real confirmation (message or reference number). It never retries a submission whose result is unclear.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Page

from backend.agents.validator import build_snapshot, snapshot_hash
from backend.browser.action_executor import RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter, _same
from backend.browser.form_inspector import inspect_page
from backend.database import repositories as repo
from backend.database.models import WorkflowStatus
from backend.security.url_policy import URLPolicy, host_of
from backend.services.normalize import checkbox_checked, classify
from backend.services.resume_service import is_allowed_upload

log = logging.getLogger(__name__)


@dataclass
class SubmitResult:
    status: str  # SUBMITTED | SUBMISSION_UNVERIFIED | REFUSED | REJECTED_BY_PORTAL
    detail: str
    confirmation_ref: str | None = None
    errors: list[str] | None = None


class SubmissionGuard:
    def __init__(self, page: Page, adapter: BaseATSAdapter, policy: URLPolicy, executor: RestrictedExecutor):
        self.page, self.adapter, self.policy, self.ex = page, adapter, policy, executor

    async def verify(self, app_id: int, token: str, state: Mapping[str, Any]) -> tuple[bool, str, dict | None]:
        appr = repo.get_approval(token) if token else None
        if not appr or appr["application_id"] != app_id:
            return False, "no approval found for this application", None
        if appr["used_at"] is not None:
            return False, "this approval was already used", None
        if appr["invalidated_at"] is not None:
            return False, "this approval is no longer valid", None
        app = repo.get_application(app_id)
        if not app or app["status"] in (WorkflowStatus.SUBMITTED.value, WorkflowStatus.SUBMISSION_UNVERIFIED.value):
            return False, "this application was already submitted", None
        current = build_snapshot(state, self.page.url)
        if snapshot_hash(current) != appr["snapshot_hash"]:
            repo.invalidate_approvals(app_id, "application changed after approval")
            return False, "the application changed after you approved it; please review again", None
        if not self.policy.is_allowed(self.page.url) or host_of(self.page.url) != appr["snapshot"]["destination_domain"]:
            return False, "the page is not on the approved site", None
        if not state.get("resume_path") or not is_allowed_upload(state["resume_path"], state.get("resume_sha") or ""):
            return False, "the resume file changed after approval", None
        mismatch = await self._live_mismatch(state)
        if mismatch:
            repo.invalidate_approvals(app_id, f"field changed: {mismatch}")
            return False, f"“{mismatch}” changed on the page after you approved; please review again", None
        return True, "verified", appr

    async def _live_mismatch(self, state: Mapping[str, Any]) -> str | None:
        info = await inspect_page(self.page)
        page_index = state.get("page_index", 0)
        approved = {k.split(":", 1)[1]: a for k, a in (state.get("all_answers") or {}).items()
                    if k.startswith(f"{page_index}:") and a.get("status") == "RESOLVED"}
        for f in info["fields"]:
            a = approved.get(f.ref)
            if not a or f.type == "file" or a.get("value") in (None, ""):
                continue
            if f.type == "checkbox":
                if not f.options and checkbox_checked(str(a["value"])) != (f.current_value == "checked"):
                    return f.label
                continue
            if f.current_value is None or not _same(f.current_value, str(a["value"])):
                return f.label
        return None

    async def submit(self, app_id: int, token: str, state: Mapping[str, Any]) -> SubmitResult:
        ok, why, appr = await self.verify(app_id, token, state)
        if not ok or appr is None:
            return SubmitResult("REFUSED", why)
        # Tick only the declarations you confirmed in this approval.
        confirmed = set(appr.get("declarations_confirmed") or [])
        info = await inspect_page(self.page)
        for f in info["fields"]:
            is_decl = classify(f.label)[1] == "declaration" or f.sensitivity == "declaration"
            if f.type == "checkbox" and is_decl and not f.options:
                key = _decl_key(f.label)
                if key in confirmed and f.current_value != "checked":
                    f.sensitivity = "declaration"
                    await self.ex.set_checkbox(f, "yes", privileged=True)
                elif key not in confirmed and f.required:
                    return SubmitResult("REFUSED", f"declaration not confirmed: {f.label[:120]}")
        errors = await self.adapter.validate_page(self.page)
        if errors:
            return SubmitResult("REFUSED", "the form still has problems: " + "; ".join(errors[:5]), errors=errors)
        control = await self.adapter.find_submit_control(self.page)
        if control is None:
            return SubmitResult("REFUSED", "could not identify exactly one submit button; submit it yourself in the "
                                           "browser if everything looks right")
        if not repo.mark_submit_attempt(app_id):
            return SubmitResult("REFUSED", "a submission attempt was already made for this application")
        if not repo.consume_approval(token):
            return SubmitResult("REFUSED", "approval could not be used (already used or invalidated)")
        loc, label = control
        before_url = self.page.url
        log.info("submitting application %s via %r", app_id, label)
        try:
            await loc.click(timeout=15000)
        except Exception as e:
            # We don't know whether the click registered: treat as unverified, never retry automatically.
            return SubmitResult("SUBMISSION_UNVERIFIED", f"the submit click raised {type(e).__name__}; check the "
                                                         "portal before trying again")
        from backend.config import get_settings

        return await self._await_outcome(before_url, label, get_settings().submit_confirm_seconds)

    async def _await_outcome(self, before_url: str, label: str, seconds: int = 30) -> SubmitResult:
        for _ in range(seconds * 2):
            await asyncio.sleep(0.5)
            try:
                ok, ref = await self.adapter.detect_confirmation(self.page)
            except Exception:
                ok, ref = False, None
            if ok:
                return SubmitResult("SUBMITTED", "confirmation shown by the portal", ref)
        # No confirmation. If the same form is still there with visible errors, the portal rejected it for sure.
        try:
            info = await inspect_page(self.page)
            still_there = any(re.sub(r"\s+", " ", n["text"]).strip() == label for n in info["nav"])
            if still_there and info["errors"] and self.page.url == before_url:
                return SubmitResult("REJECTED_BY_PORTAL", "the portal showed errors and did not accept the "
                                                          "application", errors=info["errors"][:10])
        except Exception:
            pass
        return SubmitResult("SUBMISSION_UNVERIFIED", "no confirmation appeared; check the portal or your email "
                                                     "before trying again")


def _decl_key(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (label or "").lower()).strip()[:160]
