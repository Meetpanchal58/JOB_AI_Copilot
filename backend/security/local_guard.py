"""Localhost-only protections for the API and the static site.

- Host header must be localhost/127.0.0.1 (blocks DNS-rebinding attacks from web pages you visit).
- State-changing requests need the per-launch X-MRF-Token header and, if present, a same-origin Origin.
  Other websites can't read the token: the API sends no CORS headers.
- Static serving is an allowlist: private files (your base resume, the database, generated PDFs) are never served.
"""
from __future__ import annotations

import re
import secrets
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

SESSION_TOKEN = secrets.token_urlsafe(32)
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _host(h: str) -> str:
    h = (h or "").strip().lower()
    if h.startswith("["):
        return h.split("]")[0] + "]"
    return h.split(":")[0]


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if _host(request.headers.get("host", "")) not in ALLOWED_HOSTS:
            return JSONResponse({"detail": "This app only answers on localhost."}, status_code=400)
        if request.method in UNSAFE and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail": "Cross-origin request refused."}, status_code=403)
            if not secrets.compare_digest(request.headers.get("x-mrf-token", ""), SESSION_TOKEN):
                return JSONResponse({"detail": "Missing or wrong session token. Reload the page."}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp


STATIC_ALLOW = re.compile(r"^(index\.html|assets/[\w.-]+\.(js|css)|fonts/[\w.-]+\.(ttf|woff2?)|"
                          r"data/(jobs|meta)\.json|config/base_resume\.example\.json|favicon\.ico)$")


class SafeStaticFiles(StaticFiles):
    """Serves only allow-listed files from web/. Everything else is a 404 (not even a 403 hint)."""

    def get_path(self, scope: Scope) -> str:
        path = super().get_path(scope)
        rel = path.replace("\\", "/").lstrip("/") or "index.html"
        if ".." in Path(rel).parts or not STATIC_ALLOW.match(rel):
            raise HTTPException(status_code=404)
        return path


def require_safe_job_id(job_id: str) -> str:
    if not job_id or len(job_id) > 200 or re.search(r"[\x00-\x1f]", job_id):
        raise HTTPException(status_code=400, detail="Invalid job id")
    return job_id
