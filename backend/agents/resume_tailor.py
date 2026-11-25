"""Technical-Skills-only resume tailoring.

Only `skills` changes. Every other section of the base resume is copied untouched and that is checked
programmatically (validate_preservation). A keyword is added only with evidence: an exact place in
your experience, projects, summary or certifications that shows it, or your explicit approval
(approved_extra_skills in the applicant profile). Everything else the job asks for is reported as
unsupported and left out.
"""
from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any

from backend.agents import prompts
from backend.llm.provider import Budget, LLMBudgetExceeded, LLMUnavailable, get_provider
from backend.llm.schemas import JobAnalysis, TailorProposal
from backend.services.skills_lexicon import LEXICON, Skill, item_matches, lookup, mentions

log = logging.getLogger(__name__)

NEVER_REMOVE = {"python", "sql"}
FAMILY_DOMAINS: dict[str, set[str]] = {
    "data_analyst": {"core", "analytics", "bi", "product", "experimentation", "commercial", "customer", "marketing"},
    "business_analyst": {"core", "analytics", "bi", "commercial", "experimentation", "product"},
    "data_scientist": {"core", "analytics", "stats", "ml", "experimentation"},
    "ml_engineer": {"core", "ml", "engineering", "data_eng", "cloud"},
    "genai": {"core", "genai", "ml", "engineering"},
    "other": {"core", "analytics"},
}
AFFINITY: dict[str, set[str]] = {
    "ml": {"stats", "analytics"}, "experimentation": {"stats"}, "bi": {"analytics"},
    "product": {"analytics", "bi"}, "marketing": {"customer", "experimentation"}, "commercial": {"analytics"},
    "customer": {"analytics"}, "genai": {"engineering"}, "forecasting": {"stats"}, "cloud": {"data_eng"},
    "data_eng": {"cloud"}, "risk": {"ml", "stats"},
}


class TailoringError(Exception):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def evidence_corpus(resume: dict[str, Any]) -> list[tuple[str, str]]:
    """Every non-skills place in the resume that can prove a skill: (reference, text)."""
    out: list[tuple[str, str]] = []
    if resume.get("summary"):
        out.append(("summary", str(resume["summary"])))
    for i, e in enumerate(resume.get("experience") or []):
        for j, b in enumerate(e.get("bullets") or []):
            out.append((f"experience[{i}].bullets[{j}]", f"{b.get('lead') or ''}: {b.get('text') or ''}"))
    for i, p in enumerate(resume.get("projects") or []):
        out.append((f"projects[{i}].stack", f"{p.get('name') or ''} {p.get('stack') or ''}"))
        for j, b in enumerate(p.get("bullets") or []):
            out.append((f"projects[{i}].bullets[{j}]", f"{b.get('lead') or ''}: {b.get('text') or ''}"))
    if resume.get("certifications"):
        out.append(("certifications", str(resume["certifications"])))
    return out


def find_evidence(corpus: list[tuple[str, str]], skill: Skill) -> tuple[str, str] | None:
    for ref, text in corpus:
        hit = mentions(text, skill)
        if hit:
            pos = text.lower().find(hit.lower())
            snippet = text[max(0, pos - 50): pos + len(hit) + 50].strip()
            return ref, snippet
    return None


def _skill_for_keyword(keyword: str) -> Skill:
    return lookup(keyword) or Skill(keyword, "unknown")


def _place(category_domains: list[set[str]], categories: list[str], skill: Skill) -> int:
    scores = [(len({skill.domain} & doms), -i) for i, doms in enumerate(category_domains)]
    best = max(scores) if scores else (0, 0)
    if best[0] > 0:
        return -best[1]
    name_hints = {"bi": "bi", "product": "analytics", "experimentation": "analytics", "commercial": "analytics",
                  "ml": "machine", "genai": "ai", "cloud": "cloud", "data_eng": "engineering", "core": "language",
                  "stats": "analytics", "analytics": "analytics", "marketing": "analytics", "customer": "analytics"}
    hint = name_hints.get(skill.domain)
    for i, c in enumerate(categories):
        if hint and hint in c.lower():
            return i
    return 0


def tailor_skills(base: dict[str, Any], analysis: JobAnalysis, approved_extra: list[str] | None = None, *,
                  use_llm: bool = True, budget: Budget | None = None, app_id: int | None = None,
                  jd_text: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (tailored resume, keyword change report). Never mutates `base`."""
    if not isinstance(base.get("skills"), list) or not base["skills"]:
        raise TailoringError("the base resume has no Technical Skills section")
    approved = {_norm(a): a for a in (approved_extra or [])}
    corpus = evidence_corpus(base)
    categories = [str(s.get("category") or "") for s in base["skills"]]
    base_items: list[list[str]] = [[str(i) for i in (s.get("items") or [])] for s in base["skills"]]
    jd_skills = analysis.skills
    jd_order = {s.keyword.lower(): (0 if s.mandatory else 1, i) for i, s in enumerate(jd_skills)}
    active = {_skill_for_keyword(s.keyword).domain for s in jd_skills}
    keep_domains = set(FAMILY_DOMAINS.get(analysis.role_family, FAMILY_DOMAINS["other"])) | active
    for d in list(active):
        keep_domains |= AFFINITY.get(d, set())

    retained: list[str] = []
    added: list[dict[str, Any]] = []
    unsupported: list[dict[str, Any]] = []
    evidence_refs: list[dict[str, Any]] = []
    item_rank: dict[str, tuple[int, int]] = {}

    for js in jd_skills:
        sk = _skill_for_keyword(js.keyword)
        matched = [it for items in base_items for it in items if item_matches(it, sk) or _norm(it) == _norm(js.keyword)]
        if matched:
            for it in matched:
                if it not in retained:
                    retained.append(it)
                item_rank.setdefault(it, jd_order.get(js.keyword.lower(), (2, 999)))
            continue
        ev = find_evidence(corpus, sk) if sk.domain != "unknown" else None
        if ev is None and sk.domain == "unknown":
            # Not in the lexicon: accept only a verbatim mention in the resume.
            for ref, text in corpus:
                if re.search(r"(?<![a-z0-9])" + re.escape(js.keyword.lower()) + r"(?![a-z0-9])", text.lower()):
                    ev = (ref, js.keyword)
                    break
        if ev:
            added.append({"keyword": js.keyword, "mandatory": js.mandatory, "evidence": ev[1], "reference": ev[0]})
            evidence_refs.append({"keyword": js.keyword, "reference": ev[0], "quote": ev[1]})
        elif _norm(js.keyword) in approved:
            added.append({"keyword": js.keyword, "mandatory": js.mandatory, "evidence": "approved",
                          "reference": "applicant_profile.approved_extra_skills"})
            evidence_refs.append({"keyword": js.keyword, "reference": "applicant_profile.approved_extra_skills",
                                  "quote": "approved by you"})
        else:
            unsupported.append({"keyword": js.keyword, "mandatory": js.mandatory,
                                "reason": "not shown in your experience, projects or certifications"})

    removed: list[dict[str, Any]] = []
    kept_items: list[list[str]] = []
    for items in base_items:
        keep: list[str] = []
        for it in items:
            if it in retained or _norm(it) in NEVER_REMOVE:
                keep.append(it)
                continue
            entry = lookup(it)
            if entry is None or entry.domain in keep_domains:
                keep.append(it)
            else:
                removed.append({"keyword": it, "reason": f"{entry.domain} skill not asked for in this role"})
        kept_items.append(keep)

    # LLM refinement (optional): only validated changes are applied.
    if use_llm and get_provider().available() and jd_text:
        _llm_refine(base, corpus, approved, kept_items, base_items, added, removed, retained, evidence_refs,
                    analysis, jd_text, budget, app_id)

    category_domains = [{(lookup(i) or Skill(i, "unknown")).domain for i in items} for items in base_items]
    for a in added:
        sk = _skill_for_keyword(a["keyword"])
        idx = _place(category_domains, categories, sk)
        if not any(_norm(x) == _norm(a["keyword"]) for x in kept_items[idx]):
            kept_items[idx].append(a["keyword"])
        item_rank.setdefault(a["keyword"], jd_order.get(a["keyword"].lower(), (2, 999)))

    new_skills = []
    for cat, items, orig in zip(categories, kept_items, base_items, strict=False):
        if not items:
            continue
        pos = {it: i for i, it in enumerate(orig)}
        ordered = sorted(items, key=lambda it: (item_rank.get(it, (3, 0))[0], item_rank.get(it, (3, 0))[1],
                                                pos.get(it, 1000)))
        new_skills.append({"category": cat, "items": ordered})

    tailored = copy.deepcopy(base)
    tailored["skills"] = new_skills
    report = {
        "retained_keywords": retained,
        "added_keywords": [a["keyword"] for a in added],
        "removed_keywords": [r["keyword"] for r in removed],
        "unsupported_keywords": [u["keyword"] for u in unsupported],
        "evidence_references": evidence_refs,
        "details": {"added": added, "removed": removed, "unsupported": unsupported,
                    "role_family": analysis.role_family},
    }
    problems = validate_preservation(base, tailored, approved_extra or [], report)
    if problems:
        raise TailoringError("; ".join(problems))
    return tailored, report


def _llm_refine(base, corpus, approved, kept_items, base_items, added, removed, retained, evidence_refs,
                analysis, jd_text, budget, app_id) -> None:
    payload = {"skills": base["skills"], "experience_and_projects": [t for _, t in corpus],
               "approved_skills": list(approved.values())}
    try:
        prop = get_provider().structured(
            TailorProposal, prompts.SKILLS_TAILOR,
            f"Resume (verified):\n{json.dumps(payload, ensure_ascii=False)}\n\nJob:\n{prompts.untrusted(jd_text)}",
            purpose="skills_tailor", prompt_version=prompts.SKILLS_TAILOR_V, budget=budget, app_id=app_id)
    except (LLMUnavailable, LLMBudgetExceeded, ValueError) as e:
        log.info("LLM tailoring skipped: %s", e)
        return
    except Exception as e:
        log.warning("LLM tailoring failed: %s", type(e).__name__)
        return
    corpus_text = _norm(" ".join(t for _, t in corpus))
    jd_low = _norm(jd_text)
    have = {_norm(a["keyword"]) for a in added} | {_norm(i) for items in kept_items for i in items}
    for a in prop.add:
        k = a.keyword.strip()
        if not k or _norm(k) in have or _norm(k) not in jd_low:
            continue
        ev = (a.evidence or "").strip()
        if _norm(ev) == "approved" and _norm(k) in approved:
            added.append({"keyword": k, "mandatory": False, "evidence": "approved",
                          "reference": "applicant_profile.approved_extra_skills"})
        elif len(ev) >= 8 and _norm(ev) in corpus_text and (mentions(ev, _skill_for_keyword(k))
                                                           or _norm(k) in _norm(ev)):
            added.append({"keyword": k, "mandatory": False, "evidence": ev, "reference": "llm-quoted"})
            evidence_refs.append({"keyword": k, "reference": "llm-quoted", "quote": ev})
        else:
            continue
        have.add(_norm(k))
    for r in prop.remove:
        k = r.keyword.strip()
        if _norm(k) in NEVER_REMOVE or k in retained:
            continue
        for items in kept_items:
            if k in items and _norm(k) not in jd_low:
                items.remove(k)
                removed.append({"keyword": k, "reason": (r.reason or "not needed for this role")[:120]})


def _without_skills(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k != "skills"}


def validate_preservation(base: dict[str, Any], tailored: dict[str, Any], approved_extra: list[str],
                          report: dict[str, Any]) -> list[str]:
    """Programmatic guarantee: only Technical Skills changed, and every new skill has evidence."""
    problems = []
    if json.dumps(_without_skills(base), sort_keys=True) != json.dumps(_without_skills(tailored), sort_keys=True):
        changed = [k for k in set(base) | set(tailored) if k != "skills" and base.get(k) != tailored.get(k)]
        problems.append(f"non-skills sections changed: {sorted(changed)}")
    base_cats = [s.get("category") for s in base.get("skills", [])]
    for s in tailored.get("skills", []):
        if s.get("category") not in base_cats:
            problems.append(f"new skills category {s.get('category')!r}")
    base_set = {_norm(i) for s in base.get("skills", []) for i in s.get("items", [])}
    added = {_norm(a) for a in report.get("added_keywords", [])}
    with_evidence = {_norm(e["keyword"]) for e in report.get("evidence_references", [])}
    for s in tailored.get("skills", []):
        for it in s.get("items", []):
            n = _norm(it)
            if n in base_set:
                continue
            if n not in added:
                problems.append(f"skill {it!r} appeared without being reported")
            elif n not in with_evidence and n not in {_norm(a) for a in approved_extra}:
                problems.append(f"skill {it!r} added without evidence")
    return problems


def all_lexicon_names() -> list[str]:
    return [s.name for s in LEXICON]
