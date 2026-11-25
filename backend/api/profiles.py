from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from backend.llm.provider import get_provider
from backend.schemas.profile import ApplicantProfile
from backend.security.local_guard import SESSION_TOKEN
from backend.services.applicant_profile import load_base_resume, load_profile, save_base_resume, save_profile

router = APIRouter(prefix="/api", tags=["profile"])


@router.get("/health")
def health() -> dict[str, Any]:
    from backend.config import get_settings

    return {"ok": True, "llm": get_provider().available(), "base_resume": load_base_resume() is not None,
            "test_portals": get_settings().allow_local_test_portals}


@router.get("/session")
def session() -> dict[str, str]:
    """Token for state-changing calls. Readable only by pages served from this localhost origin."""
    return {"token": SESSION_TOKEN}


@router.get("/profile")
def get_profile() -> dict[str, Any]:
    p = load_profile()
    d = p.model_dump()
    d["computed"] = {"total_experience_years": p.total_experience_years(),
                     "total_experience_months": p.total_experience_months()}
    return d


@router.put("/profile")
def put_profile(profile: ApplicantProfile) -> dict[str, Any]:
    save_profile(profile)
    return get_profile()


@router.get("/profile/base-resume")
def base_resume() -> dict[str, Any]:
    """Your base resume for the feed page's PDF builder (replaces the old web-served config file)."""
    r = load_base_resume()
    if r is None:
        raise HTTPException(404, "private/base_resume.json not found")
    return r


@router.put("/profile/base-resume")
def update_base_resume(data: dict[str, Any]) -> dict[str, bool]:
    if len(json.dumps(data, ensure_ascii=False).encode()) > 512 * 1024:
        raise HTTPException(413, "Base resume JSON is limited to 512 KB")
    try:
        save_base_resume(data)
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(422, str(error)) from error
    return {"ok": True}
