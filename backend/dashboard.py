"""Job feed served behind Cloud Run authentication, with optional resume tailoring (HOSTED_TAILORING=true)."""

from __future__ import annotations

import logging
from datetime import date
import re
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from backend import hosted_tailoring
from backend.config import ROOT
from backend.services.jobs import all_jobs, feed_metadata, get_job

log = logging.getLogger("job-ai-dashboard")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if hosted_tailoring.enabled():
        for note in hosted_tailoring.prepare():
            log.warning("Resume tailoring: %s", note)
    yield


app = FastAPI(title="Job AI Copilot dashboard", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

_page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
DASHBOARD_HTML = re.sub(r"<!-- local-only -->.*?<!-- /local-only -->", "", _page, flags=re.DOTALL)
DASHBOARD_HTML = (ROOT / "web" / "hosted.html").read_text(encoding="utf-8")


@app.middleware("http")
async def dashboard_headers(request, call_next) -> Response:
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    )
    return response


@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
def index() -> str:
    return DASHBOARD_HTML


@app.get("/healthz")
def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/api/feed/jobs")
def jobs() -> list[dict[str, Any]]:
    try:
        from backend.services.applicant_profile import load_base_resume
        from backend.services.personalized_match import match
        base = load_base_resume() if hosted_tailoring.enabled() else None
        return [{**j, "match": match(j, base)} for j in all_jobs()
                if j.get("status") != "closed" and not (j.get("closingDate") and j["closingDate"] < date.today().isoformat())]
    except (OSError, ValueError) as error:
        raise HTTPException(503, "The job feed could not be read.") from error


@app.get("/api/feed/meta")
def meta() -> dict[str, Any]:
    return feed_metadata()


@app.get("/api/features")
def features() -> dict[str, bool]:
    return {"tailoring": hosted_tailoring.enabled()}


class TailorBody(BaseModel):
    job_id: str = Field(min_length=1, max_length=200)
    selected_add: list[str] = Field(default_factory=list, max_length=100)
    selected_remove: list[str] = Field(default_factory=list, max_length=100)
    preview: bool = False
    confirmed_extra: list[str] = Field(default_factory=list, max_length=100)


@app.post("/api/tailor")
def tailor(body: TailorBody, request: Request) -> dict[str, Any]:
    if not hosted_tailoring.enabled():
        raise HTTPException(404, "Not Found")
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Cross-site request refused.")
    job = get_job(body.job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    if not str(job.get("descriptionText") or "").strip():
        raise HTTPException(422, "This job has no saved description to tailor against.")
    try:
        return hosted_tailoring.tailor(job, body.selected_add, body.selected_remove, body.preview, body.confirmed_extra)
    except hosted_tailoring.ResumeMissing as error:
        raise HTTPException(503, str(error)) from error
    except Exception as error:
        from backend.agents.resume_tailor import TailoringError
        if isinstance(error, TailoringError):
            raise HTTPException(422, str(error)) from error
        log.exception("tailoring failed for %s", body.job_id)
        raise HTTPException(422, "Tailoring failed. You can use your original resume.") from error
