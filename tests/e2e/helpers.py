"""Drive the real workflow (LangGraph + Playwright) against mock portals, acting as the user would."""
from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any

from backend.browser.manager import manager
from backend.database import repositories as repo

TERMINAL = {"SUBMITTED", "FAILED", "CANCELLED", "SUBMISSION_UNVERIFIED", "JOB_CLOSED", "ALREADY_APPLIED"}


async def wait_pause(runner, app_id: int, timeout: float = 90) -> dict[str, Any]:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not runner.running(app_id):
            st = await runner.state(app_id)
            a = repo.get_application(app_id)
            if st.get("_waiting") or a["status"] in TERMINAL:
                return st
        await asyncio.sleep(0.2)
    raise TimeoutError(f"application {app_id} did not pause; events: "
                       f"{[e['message'] for e in repo.list_events(app_id)][-5:]}")


def approve(app_id: int, st: dict[str, Any], declarations: list[str] | None = None) -> str:
    """What POST /approve does: a single-use token bound to the current snapshot hash."""
    tok = secrets.token_urlsafe(32)
    decl = declarations if declarations is not None else [d["key"] for d in st["needs"]["declarations"]]
    repo.create_approval(app_id, tok, st["approval_hash"], st["approval_snapshot"], decl)
    return tok


async def sign_in_workday(st: dict[str, Any]) -> None:
    pg = manager.page(st["browser_session_id"])
    await pg.fill("#email-signin", "asha.tester@example.com")
    await pg.fill("#password", "not-a-real-password")
    await pg.click('[data-automation-id="signInSubmitButton"]')


def answer_all(needs: dict[str, Any], overrides: dict[str, str] | None = None) -> dict[str, Any]:
    ans = {}
    for f in needs["fields"]:
        val = (overrides or {}).get(f["label"])
        ans[f["ref"]] = val if val is not None else (f["options"][0] if f["options"] else "test answer")
    return {"answers": ans, "declarations_confirmed": [d["key"] for d in needs.get("declarations", [])]}


def events(app_id: int) -> list[str]:
    return [e["message"] for e in repo.list_events(app_id)]
