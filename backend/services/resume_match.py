"""Estimate job fit from the local base resume and verified employment dates."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from backend.agents.job_analyzer import deterministic_analysis
from backend.agents.resume_tailor import evidence_corpus
from backend.services.skills_lexicon import find_in_text

EXPERIENCE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*\+?\s*(?:(?:[-–—]|to)\s*\d+(?:\.\d+)?\s*\+?\s*)?"
    r"years?\s+(?:of\s+)?(?:[\w-]+\s+){0,5}?experience\b",
    re.IGNORECASE,
)


def resume_skills(resume: dict[str, Any]) -> frozenset[str]:
    catalog = [str(item) for section in resume.get("skills", []) for item in section.get("items", [])]
    evidence = [text for _, text in evidence_corpus(resume)]
    return frozenset(skill.name for skill, _ in find_in_text("\n".join(catalog + evidence)))


@lru_cache(maxsize=2048)
def estimate(title: str, description: str, skills: frozenset[str], months: int | None) -> dict[str, str]:
    analysis = deterministic_analysis(title, description)
    listed = {skill.keyword for skill in analysis.skills}
    if not listed:
        return {"level": "unrated", "reason": "The listing has too little identifiable skill information."}
    required = {skill.keyword for skill in analysis.skills if skill.mandatory}
    matched = listed & skills
    missing = required - skills
    coverage = len(matched) / len(listed)
    requirement = EXPERIENCE.search(description)
    minimum = float(requirement.group(1)) if requirement else None
    reason = [f"{len(matched)} of {len(listed)} listed skills found in your resume"]
    if missing:
        reason.append("required skills missing: " + ", ".join(sorted(missing)[:5]))
    if minimum is not None:
        reason.append(f"listed experience: {minimum:g}+ years")
        reason.append(f"verified experience: {months / 12:g} years" if months is not None else "experience dates unavailable")
    if coverage < 0.4 or (minimum is not None and months is not None and months < minimum * 12):
        level = "low"
    elif coverage >= 0.75 and not missing and (minimum is None or months is not None):
        level = "high"
    else:
        level = "medium"
    return {"level": level, "reason": ". ".join(reason) + "."}
