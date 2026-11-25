from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend.agents.job_analyzer import analyze_job
from backend.config import get_settings
from backend.database import repositories as repo
from backend.schemas.api import TailorRequest
from backend.security.local_guard import require_safe_job_id
from backend.services import resume_service
from backend.services.applicant_profile import load_profile
from backend.services.jobs import get_job

router = APIRouter(prefix="/api/resumes", tags=["resumes"])


def _public(v: dict[str, Any]) -> dict[str, Any]:
    return {k: v[k] for k in v if k != "file_path"}


@router.post("/tailor")
def tailor(req: TailorRequest) -> dict[str, Any]:
    job = get_job(require_safe_job_id(req.job_id))
    if job is None:
        raise HTTPException(404, "Unknown job")
    analysis = analyze_job(str(job.get("title") or ""), str(job.get("descriptionText") or ""),
                           use_llm=load_profile().allow_llm_processing)
    try:
        v = resume_service.build_tailored(job, analysis)
    except Exception as e:
        raise HTTPException(422, f"Tailoring failed: {e}. You can use your original resume.") from e
    return _public(v)


@router.get("/{rid}")
def get_resume(rid: int) -> dict[str, Any]:
    v = repo.get_resume_version(rid)
    if not v:
        raise HTTPException(404, "Unknown resume version")
    return _public(v)


@router.get("/{rid}/file")
def resume_file(rid: int) -> FileResponse:
    v = repo.get_resume_version(rid)
    if not v:
        raise HTTPException(404, "Unknown resume version")
    p = Path(v["file_path"]).resolve()
    root = get_settings().resumes_dir.resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404, "File not available")
    return FileResponse(p, media_type="application/pdf", filename=v["file_name"],
                        headers={"Cache-Control": "no-store"})
