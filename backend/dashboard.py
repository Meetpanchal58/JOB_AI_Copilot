"""Read-only job feed served behind Cloud Run authentication."""

from __future__ import annotations

import re
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response

from backend.config import ROOT
from backend.services.jobs import all_jobs, feed_metadata

app = FastAPI(title="Job AI Copilot dashboard", docs_url=None, redoc_url=None, openapi_url=None)

_page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
DASHBOARD_HTML = re.sub(r"<!-- local-only -->.*?<!-- /local-only -->", "", _page, flags=re.DOTALL)
DASHBOARD_HTML = DASHBOARD_HTML.replace("<html>", "<html data-hosted-feed>", 1)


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
        return all_jobs()
    except (OSError, ValueError) as error:
        raise HTTPException(503, "The job feed could not be read.") from error


@app.get("/api/feed/meta")
def meta() -> dict[str, Any]:
    return feed_metadata()
