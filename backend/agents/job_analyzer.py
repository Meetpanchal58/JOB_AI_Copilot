"""Job description analysis: required and preferred skills, years, location, role family.

Deterministic extraction always runs. If an LLM is configured, its extraction is merged in, but only
keywords whose quote really appears in the job description survive (no invented requirements).
Results are cached by job-description hash (job descriptions are public, non-sensitive data).
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Literal

from sqlalchemy import select

from backend.agents import prompts
from backend.database.connection import session_scope
from backend.database.models import JobAnalysisCache
from backend.llm.provider import Budget, LLMBudgetExceeded, LLMUnavailable, get_provider
from backend.llm.schemas import JDSkill, JobAnalysis
from backend.services.skills_lexicon import find_in_text, lookup

log = logging.getLogger(__name__)

MANDATORY_RX = re.compile(r"\b(required|requirements?|must|minimum|mandatory|essential|need to have|you have|"
                          r"what you.ll need|qualifications|proficien|strong|expert|hands-on)\b", re.I)
PREFERRED_RX = re.compile(r"\b(preferred|nice to have|nice-to-have|plus|bonus|desirable|good to have|ideally|"
                          r"advantage|familiarity)\b", re.I)
SECTION_PREF_RX = re.compile(r"^\s*(preferred|nice to have|good to have|bonus|desirable|additional)\b.*$", re.I | re.M)
SECTION_REQ_RX = re.compile(r"^\s*(requirements|required|qualifications|basic qualifications|minimum qualifications|"
                            r"what you.ll need|must have|skills)\b.*$", re.I | re.M)


def jd_hash(text: str) -> str:
    return hashlib.sha256((text or "").strip().encode()).hexdigest()


def role_family(title: str, jd: str) -> str:
    t = (title or "").lower()
    if re.search(r"business analy", t):
        return "business_analyst"
    if re.search(r"gen ?ai|llm|applied ai|ai engineer", t):
        return "genai"
    if re.search(r"machine learning engineer|ml engineer", t):
        return "ml_engineer"
    if re.search(r"data scien|decision scien|machine learning|\bml\b|scientist", t):
        return "data_scientist"
    if re.search(r"analy|insight|bi\b|business intelligence|reporting", t):
        return "data_analyst"
    return "other"


def _section_map(jd: str) -> list[tuple[int, str]]:
    marks = [(m.start(), "preferred") for m in SECTION_PREF_RX.finditer(jd)]
    marks += [(m.start(), "required") for m in SECTION_REQ_RX.finditer(jd)]
    return sorted(marks)


def _section_at(marks: list[tuple[int, str]], pos: int) -> str | None:
    cur = None
    for start, kind in marks:
        if start <= pos:
            cur = kind
        else:
            break
    return cur


def deterministic_analysis(title: str, jd: str) -> JobAnalysis:
    jd = jd or ""
    marks = _section_map(jd)
    skills: list[JDSkill] = []
    for skill, hit in find_in_text(jd):
        pos = jd.lower().find(hit.lower())
        start = max(jd.rfind("\n", 0, pos), jd.rfind(". ", 0, pos)) + 1
        end_candidates = [i for i in (jd.find("\n", pos), jd.find(". ", pos)) if i != -1]
        end = min(end_candidates) if end_candidates else len(jd)
        sentence = jd[start:end].strip()
        section = _section_at(marks, pos)
        if PREFERRED_RX.search(sentence) or section == "preferred":
            mandatory = False
        elif MANDATORY_RX.search(sentence) or section == "required":
            mandatory = True
        else:
            mandatory = False
        skills.append(JDSkill(keyword=skill.name, mandatory=mandatory, quote=sentence[:200] or hit))
    years = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:-|–|to)?\s*(\d+(?:\.\d+)?)?\s*\+?\s*years?", jd, re.I)
    mn = float(years.group(1)) if years else None
    mx = float(years.group(2)) if years and years.group(2) else None
    mode: Literal["hybrid", "onsite", "remote", "unknown"] = "hybrid" if re.search(r"hybrid", jd, re.I) else "remote" if re.search(r"\bremote\b", jd, re.I) else \
        "onsite" if re.search(r"on-?site|work from office", jd, re.I) else "unknown"
    return JobAnalysis(title=title, skills=skills, min_years=mn, max_years=mx, work_mode=mode,
                       role_family=role_family(title, jd))  # type: ignore[arg-type]


def _validated_llm(title: str, jd: str, budget: Budget | None, app_id: int | None) -> JobAnalysis | None:
    p = get_provider()
    if not p.available():
        return None
    try:
        out = p.structured(JobAnalysis, prompts.JOB_ANALYZER, f"Job title: {title}\n{prompts.untrusted(jd)}",
                           purpose="job_analysis", prompt_version=prompts.JOB_ANALYZER_V, budget=budget, app_id=app_id)
    except (LLMUnavailable, LLMBudgetExceeded, ValueError) as e:
        log.info("LLM job analysis skipped: %s", e)
        return None
    except Exception as e:  # network/provider errors: deterministic result is enough
        log.warning("LLM job analysis failed: %s", type(e).__name__)
        return None
    low = re.sub(r"\s+", " ", jd.lower())
    kept = [s for s in out.skills
            if s.keyword.strip() and (s.keyword.lower() in low or re.sub(r"\s+", " ", s.quote.lower())[:80] in low)]
    out.skills = kept
    return out


def analyze_job(title: str, jd: str, *, budget: Budget | None = None, app_id: int | None = None,
                use_llm: bool = True) -> JobAnalysis:
    h = jd_hash(f"{title}\n{jd}")
    version = prompts.JOB_ANALYZER_V + ("+llm" if use_llm and get_provider().available() else "")
    with session_scope() as s:
        row = s.scalars(select(JobAnalysisCache).where(JobAnalysisCache.jd_hash == h)).first()
        if row and row.prompt_version == version:
            return JobAnalysis.model_validate(row.analysis)
    result = deterministic_analysis(title, jd)
    llm = _validated_llm(title, jd, budget, app_id) if use_llm else None
    if llm:
        have = {s.keyword.lower() for s in result.skills}
        for sk in llm.skills:
            entry = lookup(sk.keyword)
            name = entry.name if entry else sk.keyword
            if name.lower() not in have:
                result.skills.append(JDSkill(keyword=name, mandatory=sk.mandatory, quote=sk.quote))
                have.add(name.lower())
        result.responsibilities, result.qualifications = llm.responsibilities, llm.qualifications
        result.location = llm.location or result.location
        result.min_years = result.min_years if result.min_years is not None else llm.min_years
    with session_scope() as s:
        row = s.scalars(select(JobAnalysisCache).where(JobAnalysisCache.jd_hash == h)).first()
        if row:
            row.analysis, row.prompt_version = result.model_dump(), version
        else:
            s.add(JobAnalysisCache(jd_hash=h, prompt_version=version, analysis=result.model_dump()))
    return result
