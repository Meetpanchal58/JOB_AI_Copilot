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


def tailor(job: dict[str, Any], selected_add=None, selected_remove=None, preview=False, confirmed_extra=None) -> dict[str, Any]:
    from backend.agents.job_analyzer import deterministic_analysis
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
    use_llm = False
    budget = Budget(max_calls=s.max_llm_calls, max_tokens=s.max_llm_tokens)
    jd = str(job.get("descriptionText") or "")
    analysis = deterministic_analysis(str(job.get("title") or ""), jd)
    tailored, report = tailor_skills(base, analysis, [], budget=budget, jd_text=jd,
                                     use_llm=False)
    from backend.services.personalized_match import keyword_rows, coverage, skills_text, contains
    from backend.agents.resume_tailor import evidence_corpus, validate_preservation, TailoringError
    import copy
    rows = keyword_rows(str(job.get("title") or ""), jd)
    evidence = evidence_corpus(base)
    before_text = skills_text(base)
    # Exact resume evidence only; learning interests and broad aliases do not establish skills.
    additions = []
    for k in rows:
        if not contains(before_text, k):
            hit = next(((ref, t) for ref, t in evidence if contains(t, k)), None)
            if hit:
                additions.append({"keyword": k, "reference": hit[0], "evidence": hit[1], "mandatory": rows[k]})
    removals = [r for r in report["details"]["removed"] if not any(
        contains(r["keyword"], k) for k in rows) and not contains(jd, r["keyword"])]
    full_evidence = "\n".join(t for _, t in evidence)
    missing = [k for k in rows if not contains(before_text + "\n" + full_evidence, k)]
    confirmed = set(confirmed_extra or [])
    if not confirmed <= set(missing):
        raise TailoringError("Confirmed skills must be missing JD keywords.")
    for k in sorted(confirmed):
        additions.append({"keyword": k, "reference": "user_confirmation",
                          "evidence": "Personally confirmed by applicant", "mandatory": rows[k]})
    allowed_add = {a["keyword"] for a in additions}
    allowed_remove = {r["keyword"] for r in removals}
    add = set(selected_add or []) | confirmed
    remove = set(selected_remove or [])
    if not add <= allowed_add or not remove <= allowed_remove:
        raise TailoringError("Selection is not supported by the resume or job description.")
    tailored = copy.deepcopy(base)
    for s in tailored["skills"]:
        s["items"] = [i for i in s["items"] if i not in remove]
    from backend.agents.resume_tailor import _place, _skill_for_keyword
    categories = [s["category"] for s in tailored["skills"]]
    domains = [{_skill_for_keyword(i).domain for i in s["items"]} for s in tailored["skills"]]
    for a in additions:
        k = a["keyword"]
        if k in add:
            idx = _place(domains, categories, _skill_for_keyword(k))
            tailored["skills"][idx]["items"].append(k)
    tailored["skills"] = [s for s in tailored["skills"] if s["items"]]
    validation = {"added_keywords": sorted(add), "evidence_references": [a for a in additions if a["keyword"] in add]}
    if validate_preservation(base, tailored, sorted(confirmed), validation):
        raise TailoringError("Resume preservation failed")
    after_text = skills_text(tailored)
    full_evidence = "\n".join(t for _, t in evidence)
    scoring = {"ats_before": coverage(rows, before_text), "ats_after": coverage(rows, after_text),
               "full_resume_before": coverage(rows, before_text + "\n" + full_evidence),
               "full_resume_after": coverage(rows, after_text + "\n" + full_evidence),
               "suggestions": {"add": additions, "remove": removals},
               "matched": [k for k in rows if contains(before_text, k)],
               "missing": missing, "confirmed_extra": sorted(confirmed)}
    if preview:
        return scoring
    name = file_name(base, job)
    with tempfile.TemporaryDirectory() as directory:
        info = render_pdf(tailored, Path(directory) / name)
        pdf = Path(info["path"]).read_bytes()
    return {"file_name": name, "pages": info["pages"],
            "llm_used": bool(use_llm and get_provider().available()),
            "skills_before": base.get("skills", []), "skills_after": tailored["skills"],
            "added": sorted(add), "removed": sorted(remove),
            "unsupported": [k for k in scoring["missing"] if k not in confirmed], **scoring,
            "details": {"added": [a for a in additions if a["keyword"] in add], "removed": [r for r in removals if r["keyword"] in remove]},
            "scale": info["scale"], "layout_warning": info["pages"] > 1 or info["scale"] < 0.95,
            "pdf_base64": base64.b64encode(pdf).decode("ascii")}
