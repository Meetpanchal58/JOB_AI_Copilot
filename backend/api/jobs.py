from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.database import repositories as repo
from backend.services.applicant_profile import load_base_resume, load_profile
from backend.services.jobs import all_jobs, ats_distribution, ats_hint, feed_metadata
from backend.services.resume_match import estimate, resume_skills

router = APIRouter(prefix="/api", tags=["jobs"])

# Automation support level per adapter, shown on the Auto Apply button.
SUPPORT = {"workday": "full", "greenhouse": "full", "lever": "full", "ashby": "partial", "smartrecruiters": "partial",
           "oracle_hcm": "partial", "successfactors": "partial", "icims": "partial", "eightfold": "partial",
           "generic": "assisted"}


@router.get("/jobs")
def list_jobs() -> list[dict[str, Any]]:
    apps: dict[str, dict[str, Any]] = {}
    for a in repo.list_applications():
        apps.setdefault(a["job_id"], a)  # newest first
    out = []
    try:
        base = load_base_resume()
        skills = resume_skills(base) if base else frozenset()
        months = load_profile().total_experience_months() if base else None
    except (OSError, ValueError, TypeError, AttributeError):
        skills, months = frozenset(), None
    for j in all_jobs():
        ats = ats_hint(j) or "generic"
        app_row = apps.get(j["id"])
        fit = estimate(str(j.get("title") or ""), str(j.get("descriptionText") or ""), skills, months) if skills else {
            "level": "unrated", "reason": "Add a base resume with skills in the local assistant."}
        out.append({"id": j["id"], "company": j.get("company"), "title": j.get("title"), "ats": ats, "fit": fit,
                    "support": SUPPORT.get(ats, "assisted"), "status": j.get("status") or "open",
                    "application": {"id": app_row["id"], "status": app_row["status"], "outcome": app_row["outcome"]} if app_row else None})
    return out


@router.get("/feed/jobs")
def feed_jobs() -> list[dict[str, Any]]:
    """The full feed (what web/data/jobs.json holds), from the configured JOBS_FILE."""
    return all_jobs()


@router.get("/feed/meta")
def feed_meta() -> dict[str, Any]:
    return feed_metadata()


@router.get("/ats-distribution")
def distribution() -> dict[str, int]:
    return ats_distribution()
