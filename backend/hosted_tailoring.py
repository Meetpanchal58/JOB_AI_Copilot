"""Optional resume tailoring for the hosted dashboard.

Same rules as the local app: only the Technical Skills section changes, and every added skill needs evidence
from the resume (backend/agents/resume_tailor.py). Nothing is stored between requests: the PDF is returned in
the response, so any Cloud Run instance can answer and restarts lose nothing. The base resume comes from a
Secret Manager file mounted into the container and is copied into a private folder under /tmp at startup.
"""
from __future__ import annotations

import base64
import shutil
import tempfile
from pathlib import Path
from typing import Any

from backend.config import get_settings


class ResumeMissing(Exception):
    pass


def enabled() -> bool:
    return get_settings().hosted_tailoring


def prepare() -> list[str]:
    """Copy the mounted resume (and optional profile) into the private folder and create the cache tables."""
    s = get_settings()
    s.private_path.mkdir(parents=True, exist_ok=True)
    notes = []
    for source, name in ((s.hosted_resume_file, "base_resume.json"), (s.hosted_profile_file, "applicant_profile.json")):
        if not source:
            continue
        src = Path(source)
        if src.is_file():
            target = s.private_path / name
            shutil.copyfile(src, target)
            target.chmod(0o600)
        else:
            notes.append(f"{name} not found at {source}")
    from backend.database.connection import get_engine
    from backend.database.models import Base

    Base.metadata.create_all(get_engine())
    return notes


def tailor(job: dict[str, Any]) -> dict[str, Any]:
    from backend.agents.job_analyzer import analyze_job
    from backend.agents.resume_tailor import tailor_skills
    from backend.llm.provider import Budget, get_provider
    from backend.services.applicant_profile import load_base_resume, load_profile
    from backend.services.resume_generator import render_pdf
    from backend.services.resume_service import file_name

    base = load_base_resume()
    if base is None:
        raise ResumeMissing("The base resume is not set up on this service.")
    s = get_settings()
    profile = load_profile()
    use_llm = profile.allow_llm_processing
    budget = Budget(max_calls=s.max_llm_calls, max_tokens=s.max_llm_tokens)
    jd = str(job.get("descriptionText") or "")
    analysis = analyze_job(str(job.get("title") or ""), jd, budget=budget, use_llm=use_llm)
    tailored, report = tailor_skills(base, analysis, profile.approved_extra_skills, budget=budget, jd_text=jd,
                                     use_llm=use_llm)
    name = file_name(base, job)
    with tempfile.TemporaryDirectory() as directory:
        info = render_pdf(tailored, Path(directory) / name)
        pdf = Path(info["path"]).read_bytes()
    return {"file_name": name, "pages": info["pages"],
            "llm_used": bool(use_llm and get_provider().available()),
            "skills_before": base.get("skills", []), "skills_after": tailored["skills"],
            "added": report["added_keywords"], "removed": report["removed_keywords"],
            "unsupported": report["unsupported_keywords"],
            "details": {k: report["details"][k] for k in ("added", "removed")},
            "pdf_base64": base64.b64encode(pdf).decode("ascii")}
