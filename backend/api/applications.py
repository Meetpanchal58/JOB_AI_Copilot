from __future__ import annotations

import asyncio
import json
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sse_starlette.sse import EventSourceResponse

from backend.database import repositories as repo
from backend.database.models import Outcome, WorkflowStatus
from backend.schemas.api import AnswerRequest, ApproveRequest, OutcomeRequest, ResumeChoice, StartRequest, SubmitRequest
from backend.security.local_guard import require_safe_job_id
from backend.services.application_runner import StartError, runner
from backend.services.event_stream import bus

router = APIRouter(prefix="/api/applications", tags=["applications"])


def _app_or_404(app_id: int) -> dict[str, Any]:
    a = repo.get_application(app_id)
    if not a:
        raise HTTPException(404, "Unknown application")
    return a


def _err(e: StartError) -> HTTPException:
    return HTTPException(e.code, {"message": str(e), "existing_id": e.existing_id})


@router.post("/start")
async def start(req: StartRequest) -> dict[str, Any]:
    try:
        return await runner.start(require_safe_job_id(req.job_id), req.resume_choice)
    except StartError as e:
        raise _err(e) from e


@router.get("")
def list_apps() -> list[dict[str, Any]]:
    return repo.list_applications()


@router.get("/{app_id}")
async def get_app(app_id: int) -> dict[str, Any]:
    a = _app_or_404(app_id)
    st = await runner.state(app_id)
    a["waiting"] = bool(st.get("_waiting"))
    a["needs"] = st.get("needs") if st.get("_waiting") else None
    a["answers"] = repo.list_answers(app_id)
    a["llm"] = repo.llm_totals(app_id)
    return a


@router.get("/{app_id}/events")
async def events(app_id: int, request: Request, after: int = 0):
    _app_or_404(app_id)
    last = int(request.headers.get("last-event-id") or after or 0)

    async def gen():
        q = bus.subscribe(app_id)
        try:
            backlog = repo.list_events(app_id, last)
            sent = last
            for ev in backlog:
                sent = ev["id"]
                yield {"id": str(ev["id"]), "event": "progress", "data": json.dumps(ev)}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    continue
                if ev["id"] <= sent:
                    continue
                sent = ev["id"]
                yield {"id": str(ev["id"]), "event": "progress", "data": json.dumps(ev)}
        finally:
            bus.unsubscribe(app_id, q)

    return EventSourceResponse(gen())


@router.get("/{app_id}/events/list")
def events_list(app_id: int, after: int = 0) -> list[dict[str, Any]]:
    _app_or_404(app_id)
    return repo.list_events(app_id, after)


@router.get("/{app_id}/review")
async def review(app_id: int) -> dict[str, Any]:
    _app_or_404(app_id)
    st = await runner.state(app_id)
    needs = st.get("needs") if st.get("_waiting") else None
    if not needs:
        raise HTTPException(409, "Nothing to review right now")
    return needs


@router.post("/{app_id}/answer")
async def answer(app_id: int, body: AnswerRequest) -> dict[str, Any]:
    _app_or_404(app_id)
    st = await runner.state(app_id)
    needs = st.get("needs") or {}
    if not st.get("_waiting"):
        raise HTTPException(409, "The workflow is not waiting for input")
    value: dict[str, Any]
    if body.verify_manual_submission:
        if needs.get("type") != "assist":
            raise HTTPException(409, "Manual submission can be checked from assisted mode")
        value = {"action": "verify_manual_submission"}
    elif needs.get("type") == "approval":
        value = {"action": "edit", "answers": body.answers}
    else:
        value = {"answers": body.answers, "remember": body.remember,
                 "declarations_confirmed": body.declarations_confirmed}
    try:
        await runner.resume(app_id, value)
    except StartError as e:
        raise _err(e) from e
    return {"ok": True}


@router.post("/{app_id}/resume")
async def choose_resume(app_id: int, body: ResumeChoice) -> dict[str, Any]:
    _app_or_404(app_id)
    st = await runner.state(app_id)
    if not st.get("_waiting") or (st.get("needs") or {}).get("type") != "approval":
        raise HTTPException(409, "You can switch resumes at the review step")
    try:
        await runner.resume(app_id, {"action": "resume", "choice": body.choice})
    except StartError as e:
        raise _err(e) from e
    return {"ok": True}


@router.post("/{app_id}/approve")
async def approve(app_id: int, body: ApproveRequest) -> dict[str, Any]:
    a = _app_or_404(app_id)
    st = await runner.state(app_id)
    needs = st.get("needs") or {}
    if not st.get("_waiting") or needs.get("type") != "approval" or a["status"] != WorkflowStatus.READY_FOR_REVIEW.value:
        raise HTTPException(409, "This application is not waiting for approval")
    if body.snapshot_hash != st.get("approval_hash") or body.snapshot_hash != needs.get("snapshot_hash"):
        raise HTTPException(409, "The application changed since you opened the review. Reload it.")
    required = {d["key"] for d in needs.get("declarations", []) if d.get("required")}
    missing = required - set(body.declarations_confirmed)
    if missing:
        raise HTTPException(400, {"message": "Confirm every required declaration first", "missing": sorted(missing)})
    known = {d["key"] for d in needs.get("declarations", [])}
    token = secrets.token_urlsafe(32)
    repo.create_approval(app_id, token, body.snapshot_hash, st.get("approval_snapshot") or {},
                         [k for k in body.declarations_confirmed if k in known])
    repo.set_status(app_id, WorkflowStatus.APPROVED, "Approved by you")
    bus.publish(app_id, "status", "Approved by you", step="approved", state="done")
    return {"token": token}


@router.post("/{app_id}/submit")
async def submit(app_id: int, body: SubmitRequest) -> dict[str, Any]:
    _app_or_404(app_id)
    appr = repo.get_approval(body.token)
    if not appr or appr["application_id"] != app_id or appr["used_at"] or appr["invalidated_at"]:
        raise HTTPException(403, "No valid approval for this application")
    st = await runner.state(app_id)
    if not st.get("_waiting") or (st.get("needs") or {}).get("type") != "approval":
        raise HTTPException(409, "This application is not waiting for submission")
    try:
        await runner.resume(app_id, {"action": "submit", "token": body.token})
    except StartError as e:
        raise _err(e) from e
    return {"ok": True}


@router.post("/{app_id}/recheck")
async def recheck(app_id: int) -> dict[str, Any]:
    """Re-read the page and refill approved answers (e.g. after something changed in the browser)."""
    _app_or_404(app_id)
    st = await runner.state(app_id)
    if not st.get("_waiting") or (st.get("needs") or {}).get("type") != "approval":
        raise HTTPException(409, "Re-check is available at the review step")
    try:
        await runner.resume(app_id, {"action": "recheck"})
    except StartError as e:
        raise _err(e) from e
    return {"ok": True}


@router.post("/{app_id}/cancel")
async def cancel(app_id: int) -> dict[str, Any]:
    try:
        await runner.cancel(app_id)
    except StartError as e:
        raise _err(e) from e
    return {"ok": True}


@router.put("/{app_id}/outcome")
def set_outcome(app_id: int, body: OutcomeRequest) -> dict[str, Any]:
    _app_or_404(app_id)
    repo.update_application(app_id, outcome=Outcome(body.outcome) if body.outcome else None)
    return _app_or_404(app_id)
