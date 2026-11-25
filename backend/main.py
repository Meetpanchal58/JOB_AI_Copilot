"""FastAPI app: the API under /api and the existing feed page from web/ (allow-listed static files only).

Run:  uvicorn backend.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from backend.api import answer_memory, applications, jobs, profiles, resumes
from backend.browser.manager import manager
from backend.config import get_settings
from backend.database.connection import init_db
from backend.security.local_guard import LocalOnlyMiddleware, SafeStaticFiles
from backend.security.redact import install_log_redaction
from backend.services.applicant_profile import bootstrap
from backend.services.application_runner import runner

log = logging.getLogger("meet-role-feed")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    s = get_settings()
    install_log_redaction(s.log_level)
    s.ensure_dirs()
    for msg in bootstrap():
        log.info(msg)
    init_db()
    await runner.startup()
    resumed = await runner.recover()
    if resumed:
        log.info("resumed %d workflow(s) after restart", len(resumed))
    yield
    await runner.shutdown()
    await manager.shutdown()


app = FastAPI(title="Meet Role Feed", version="2.0.0", lifespan=lifespan, docs_url="/api/docs",
              openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(LocalOnlyMiddleware)
for r in (jobs.router, profiles.router, resumes.router, applications.router, answer_memory.router):
    app.include_router(r)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/index.html")


app.mount("/", SafeStaticFiles(directory=str(get_settings().path(get_settings().web_dir)), html=False), name="web")
