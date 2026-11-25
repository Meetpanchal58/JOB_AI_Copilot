"""Runs application workflows in the background and routes your answers back into them.

One application holds the browser at a time (MAX_CONCURRENT_APPLICATIONS, default 1). A workflow
paused for you (login, missing info, approval) keeps its browser tab but does not block the server.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from langgraph.types import Command

from backend.agents.graph import build_graph, clear_cancel, request_cancel
from backend.config import get_settings
from backend.database import repositories as repo
from backend.database.models import TERMINAL, WorkflowStatus
from backend.security.url_policy import canonical_url
from backend.services.duplicate_detector import dedupe_key
from backend.services.event_stream import bus
from backend.services.jobs import ats_hint, company_key, get_job

log = logging.getLogger(__name__)


class StartError(Exception):
    def __init__(self, message: str, code: int = 400, existing_id: int | None = None):
        super().__init__(message)
        self.code, self.existing_id = code, existing_id


class ApplicationRunner:
    def __init__(self) -> None:
        self.graph: Any = None
        self._saver_cm: Any = None
        self._tasks: dict[int, asyncio.Task] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    async def startup(self) -> None:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        s = get_settings()
        s.ensure_dirs()
        self._saver_cm = AsyncSqliteSaver.from_conn_string(str(s.path(s.checkpoint_db)))
        saver = await self._saver_cm.__aenter__()
        self.graph = build_graph(saver)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._locks.clear()
        if self._saver_cm is not None:
            await self._saver_cm.__aexit__(None, None, None)
        self._saver_cm = None

    def _config(self, thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": get_settings().max_workflow_steps + 20}

    def active_application(self) -> dict[str, Any] | None:
        for a in repo.list_applications():
            if WorkflowStatus(a["status"]) not in TERMINAL and a["status"] != WorkflowStatus.NOT_STARTED.value:
                return a
        return None

    async def start(self, job_id: str, resume_choice: str = "tailored",
                    answers: dict[str, str] | None = None) -> dict[str, Any]:
        job = get_job(job_id)
        if job is None:
            raise StartError("Unknown job id: Auto Apply only works on jobs in your feed", 404)
        if not str(job.get("applyLink") or "").startswith(("https://", "http://127.0.0.1")):
            raise StartError("This job has no official https apply link", 400)
        active = self.active_application()
        if active and get_settings().max_concurrent_applications <= 1:
            raise StartError(f"Finish or cancel your open application first ({active['company']}, "
                             f"#{active['id']})", 409, active["id"])
        ats = ats_hint(job)
        thread_id = "app-" + uuid.uuid4().hex
        try:
            app = repo.create_application(
                job_id=job_id, company=str(job.get("company") or ""), company_key=company_key(job.get("company", "")),
                title=str(job.get("title") or ""), requisition_id=job.get("reqId"), ats_type=ats,
                apply_url=job["applyLink"], canonical_url=canonical_url(job["applyLink"]),
                dedupe_key=dedupe_key(job.get("company", ""), ats, job.get("reqId"), job["applyLink"]),
                thread_id=thread_id, resume_choice=resume_choice)
        except repo.DuplicateApplication as e:
            raise StartError(str(e), 409, e.existing_id) from e
        state = {"application_id": app["id"], "job_id": job_id, "requisition_id": job.get("reqId"),
                 "company": job.get("company"), "title": job.get("title"), "apply_url": job["applyLink"],
                 "ats_type": None, "resume_choice": resume_choice, "explicit_answers": answers or {},
                 "step_count": 0, "active_seconds": 0.0, "metrics": {}}
        bus.publish(app["id"], "status", "Auto Apply started", step="status", state="PREPARING")
        self._launch(app["id"], thread_id, state)
        return app

    def _launch(self, app_id: int, thread_id: str, graph_input: dict[str, Any] | Command | None) -> None:
        async def run():
            lock = self._locks.setdefault(app_id, asyncio.Lock())
            async with lock:
                try:
                    await self.graph.ainvoke(graph_input, self._config(thread_id))
                except Exception as e:  # graph-level crash: fail safely
                    log.exception("workflow crashed")
                    app = repo.get_application(app_id)
                    if app and app["status"] == WorkflowStatus.SUBMITTING.value:
                        repo.set_status(app_id, WorkflowStatus.SUBMISSION_UNVERIFIED,
                                        "The workflow stopped during submission; check the portal for confirmation")
                        bus.publish(app_id, "error", "Submission could not be verified", step="submitting",
                                    state="warning")
                        return
                    if app and WorkflowStatus(app["status"]) in TERMINAL:
                        return
                    repo.set_status(app_id, WorkflowStatus.FAILED, f"Workflow error: {type(e).__name__}. "
                                                                   "Nothing was submitted.")
                    bus.publish(app_id, "error", f"Workflow error: {type(e).__name__}", step="failed", state="failed")
        self._tasks[app_id] = asyncio.create_task(run())

    def running(self, app_id: int) -> bool:
        t = self._tasks.get(app_id)
        return t is not None and not t.done()

    async def state(self, app_id: int) -> dict[str, Any]:
        tid = repo.get_thread_id(app_id)
        if not tid or self.graph is None:
            return {}
        snap = await self.graph.aget_state(self._config(tid))
        values = dict(snap.values or {})
        values["_waiting"] = bool(snap.next) and bool(snap.interrupts)
        values["_next"] = list(snap.next or [])
        return values

    async def resume(self, app_id: int, value: dict[str, Any]) -> None:
        if self.running(app_id):
            raise StartError("The workflow is busy; wait for it to pause", 409)
        st = await self.state(app_id)
        if self.running(app_id):
            raise StartError("The workflow is busy; wait for it to pause", 409)
        app = repo.get_application(app_id)
        if not app or WorkflowStatus(app["status"]) in TERMINAL:
            raise StartError("The workflow has finished", 409)
        if not st.get("_waiting"):
            raise StartError("The workflow is not waiting for input", 409)
        tid = repo.get_thread_id(app_id)
        self._launch(app_id, tid or "", Command(resume=value))

    async def cancel(self, app_id: int) -> None:
        app = repo.get_application(app_id)
        if not app:
            raise StartError("Unknown application", 404)
        if WorkflowStatus(app["status"]) in TERMINAL:
            return
        if app["status"] == WorkflowStatus.SUBMITTING.value:
            raise StartError("Submission is in progress; wait for the portal result", 409)
        request_cancel(app_id)
        st = await self.state(app_id)
        if st.get("_waiting") and not self.running(app_id):
            tid = repo.get_thread_id(app_id)
            self._launch(app_id, tid or "", Command(resume={"action": "cancel"}))
        elif not self.running(app_id):
            # Nothing running and not waiting (e.g. after a crash): mark cancelled directly.
            clear_cancel(app_id)
            repo.set_status(app_id, WorkflowStatus.CANCELLED, "Cancelled by you")
            bus.publish(app_id, "step", "Application cancelled. Nothing was submitted.", step="cancelled")

    async def recover(self) -> list[int]:
        """After a restart: workflows that were mid-step (not waiting for you) are resumed from their last
        checkpoint; the browser is re-opened as needed. Waiting ones simply stay waiting."""
        resumed = []
        for a in repo.list_applications():
            if WorkflowStatus(a["status"]) in TERMINAL or a["status"] in (WorkflowStatus.NOT_STARTED.value,):
                continue
            if a["status"] == WorkflowStatus.SUBMITTING.value:
                # The previous process may already have clicked submit.
                repo.invalidate_approvals(a["id"], "the app stopped during submission")
                repo.set_status(a["id"], WorkflowStatus.SUBMISSION_UNVERIFIED,
                                "The app stopped during submission; check the portal for confirmation")
                continue
            st = await self.state(a["id"])
            if st.get("_next") and not st.get("_waiting"):
                tid = repo.get_thread_id(a["id"])
                self._launch(a["id"], tid or "", None)
                resumed.append(a["id"])
        return resumed


runner = ApplicationRunner()
