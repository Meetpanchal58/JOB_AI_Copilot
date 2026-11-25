"""Duplicate application detection: company + ATS + requisition ID, falling back to the canonical URL.

The database enforces the same key with a unique index, so two concurrent starts cannot both win.
"""
from __future__ import annotations

from typing import Any

from backend.database import repositories as repo
from backend.security.url_policy import canonical_url
from backend.services.jobs import company_key


def dedupe_key(company: str, ats: str | None, requisition_id: str | None, apply_url: str) -> str:
    req = (requisition_id or "").strip().lower()
    if req:
        return f"{company_key(company)}|{ats or 'unknown'}|{req}"
    return f"{company_key(company)}|url|{canonical_url(apply_url)}"


def existing_application(job: dict[str, Any], ats: str | None) -> dict[str, Any] | None:
    key = dedupe_key(job.get("company", ""), ats, job.get("reqId"), job.get("applyLink", ""))
    a = repo.find_blocking(key, canonical_url(job.get("applyLink", "")))
    return repo.get_application(a.id) if a else None
