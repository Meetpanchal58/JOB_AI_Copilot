"""Separate career interest, demonstrated fit and ATS keyword coverage."""
import re
import json
from functools import lru_cache
from backend.agents.job_analyzer import deterministic_analysis
from backend.agents.resume_tailor import evidence_corpus

ROLE_PATTERNS = (
    ("AI Engineer", r"\b(?:ai engineer|gen\s*ai|generative ai|agentic ai|llm|applied ai|ai/ml)\b"),
    ("ML Engineer", r"\b(?:ml engineer|machine learning engineer|mlops)\b"),
    ("Data Scientist", r"\b(?:data scien\w*|decision scien\w*|applied scientist)\b"),
    ("Data Engineer", r"\b(?:data engineer\w*|analytics engineer\w*|etl developer)\b"),
    ("PA", r"\b(?:product analy\w*|growth analy\w*|digital analy\w*)\b"),
    ("BA", r"\b(?:business analy\w*|commercial analy\w*|revenue analy\w*)\b"),
    ("DA", r"\b(?:data analy\w*|analytics|reporting analy\w*|insights? analy\w*|bi analyst|business intelligence|pricing analyst|forecasting analyst)\b"),
)
INTERESTS = (
    r"experiment|causal|incrementality|a/b test|attribution|marketing mix",
    r"customer segmentation|churn|retention|customer lifetime value|funnel|product analytics",
    r"pricing|discount|revenue planning|forecast|recommendation|growth analytics",
    r"langgraph|langchain|agentic|generative ai|\bllm\b|\brag\b|retrieval|text.to.sql",
    r"machine learning|predictive model|ranking|model evaluation",
)

# Responsibility phrases are more discriminative than incidental tool mentions.
RESPONSIBILITIES = {
    "AI Engineer": r"\b(?:build|develop|deploy|design|implement|engineer)\w*\s+(?:\w+\s+){0,5}(?:llm|rag|ai agents?|generative ai|agentic ai|genai)\b|\b(?:langgraph|retrieval augmented generation|prompt engineering|llm evaluation|agent orchestration)\b",
    "ML Engineer": r"\b(?:model serving|model deployment|mlops|training pipelines?|model monitoring|inference optimization|feature stores?)\b",
    "Data Scientist": r"\b(?:predictive modell?ing|statistical modell?ing|train(?:ing)? models?|machine learning models?|feature engineering|model evaluation|causal inference)\b",
    "Data Engineer": r"\b(?:data pipelines?|data ingestion|data warehouse|etl|elt|data orchestration|data infrastructure|data lake)\b",
    "PA": r"\b(?:product metrics|user journey|conversion funnel|product analytics|user behaviour|user behavior|activation|a/b testing|product experiments)\b",
    "BA": r"\b(?:business requirements|process mapping|business analysis|commercial analytics|revenue planning|business process|requirements gathering)\b",
    "DA": r"\b(?:data analysis|data analytics|dashboard|reporting|data visualization|data visualisation|business intelligence|data insights|ad hoc analysis)\b",
}
def role_details(title, jd):
    # Explicit role titles are strong signals, but responsibility evidence can override generic titles.
    text = re.split(r"(?im)^\s*(?:equal opportunity|benefits)\s*[:\n]", jd)[0]
    scores = {}
    hits = {}
    for name, pattern in ROLE_PATTERNS:
        title_match = bool(re.search(pattern, title, re.I))
        generic = name == "DA" and not re.search(r"data analy|bi analyst|business intelligence", title, re.I)
        terms = list(dict.fromkeys(m.group(0).lower() for m in re.finditer(RESPONSIBILITIES[name], text, re.I)))
        hits[name] = terms
        scores[name] = (3 if generic else 8) * title_match + min(12, 3 * len(terms))
    ranked = sorted(scores, key=scores.get, reverse=True)
    best = ranked[0]
    if scores[best] < 3:
        return "Other", [], "low"
    confidence = "high" if scores[best] >= 8 and scores[best] - scores[ranked[1]] >= 3 else "medium" if scores[best] >= 6 else "low"
    return best, hits[best][:4], confidence

def role(title, jd):
    return role_details(title, jd)[0]

EXP_RANGE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:(?:[-–—]|to)\s*(\d+(?:\.\d+)?)\s*\+?\s*)?(?:years?|yrs?)\b(?:\s+(?:of\s+)?(?:[\w-]+\s+){0,4}experience\b)?", re.I)
def experience_details(jd):
    candidates = []
    for m in EXP_RANGE.finditer(jd):
        if re.match(r"\s+ago\b", jd[m.end():], re.I):
            continue
        context = jd[max(0, m.start()-100):min(len(jd),m.end()+100)]
        if not re.search(r"experience|experienced|professional background", context, re.I):
            continue
        if re.search(r"\b(?:preferred|nice to have|bonus)\b", jd[max(0,m.start()-45):m.start()], re.I):
            continue
        lo = float(m.group(1))
        hi = float(m.group(2)) if m.group(2) else None
        if lo > 30 or (hi is not None and (hi < lo or hi > 40)):
            continue
        candidates.append((lo, hi, m.group(0).strip()))
    if not candidates:
        return {"min": None, "max": None, "label": "Not specified", "source": None}
    lo, hi, source = candidates[0]
    return {"min": lo, "max": hi, "label": f"{lo:g}–{hi:g} years" if hi is not None else f"{lo:g}+ years" if "+" in source else f"{lo:g} years", "source": source}

def contains(text, keyword):
    return bool(re.search(r"(?<![\w])" + re.escape(keyword).replace(r"\ ", r"\s+") + r"(?![\w])", text, re.I))

def keyword_rows(title, jd):
    # Do not treat broad aliases as proof of a specific technology or method.
    rows = {}
    for skill in deterministic_analysis(title, jd).skills:
        if contains(jd, skill.keyword):
            rows[skill.keyword] = skill.mandatory
    for keyword in ("BM25", "Hybrid RAG", "Text-to-SQL", "SQLGlot", "Cloud Run", "GCP",
                    "RFM", "ALS", "LambdaRank", "NDCG", "Data Quality", "Data Modeling",
                    "CI/CD", "MCP", "A2A", "RAGAS", "DeepEval", "Qdrant", "pgvector",
                    "Neo4j", "Kafka", "Kubernetes", "Power BI", "PostgreSQL", "MySQL",
                    "Fargate", "Redshift", "AWS", "Causal Inference", "A/B Testing"):
        if contains(jd, keyword):
            rows.setdefault(keyword, False)
    return rows

def skills_text(resume):
    return "\n".join(str(i) for s in resume.get("skills", []) for i in s.get("items", []))

def coverage(rows, text):
    total = sum(3 if required else 1 for required in rows.values())
    return round(100 * sum((3 if required else 1) for k, required in rows.items()
                           if contains(text, k)) / total) if total else None

EXCLUDED_TITLE = re.compile(r"\b(?:human resources|hr|recruiter|recruitment|talent acquisition|payroll|accounts payable|accounts receivable|data entry|desktop support|customer service|sales representative|legal counsel|director|chief|intern(?:ship)?|trainee|apprentice)\b", re.I)
# Functions outside analytics/data science/AI. A title like "Credit Risk Specialist" mentions none of the
# target role words, so a JD that happens to name SQL or dashboards must not promote it.
NON_TARGET_FUNCTION = re.compile(r"\b(?:credit|market|operational|operations|liquidity|fraud|compliance|audit|treasury|"
                                 r"underwrit\w*|collections?|relationship manager|accountant|accounts?|taxation|"
                                 r"settlements?|reconciliation|branch|rsk|kyc|aml)\b", re.I)
TARGET_TITLE_WORDS = re.compile(r"analy|data scien|decision scien|machine learning|\bml\b|\bai\b|gen ?ai|\bllm|"
                                r"insight|statistic|quant|modell?ing|business intelligence|\bbi\b|data engineer|"
                                r"scientist|experiment|forecast|pricing|growth|personali[sz]|recommend", re.I)
TECH_SIGNALS = re.compile(r"\b(?:sql|python|r language|tableau|power bi|statistics|statistical|machine learning|data model(?:ing|ling)?|data pipelines?|dashboards?|experimentation|a/b test(?:ing)?|predictive modell?ing|llm|langgraph|rag|pyspark|spark|etl|data analysis|data analytics|business intelligence|quantitative analysis|data visualization|data visualisation|data warehouse)\b", re.I)
EDU_STRICT = re.compile(r"\b(?:must have|required|mandatory|minimum qualifications?)\b[^\n.]{0,100}\b(?:b\.?tech|b\.?e\.?|bachelor(?:'s)? degree in (?:computer science|engineering)|ph\.?d\.?)\b", re.I)

def education_fit(jd, resume):
    education = " ".join(str(e.get("left", "")) for e in resume.get("education", []))
    requirement = EDU_STRICT.search(jd)
    if not requirement:
        return None, "No explicit narrow mandatory degree detected"
    quote = requirement.group(0)
    line = jd[requirement.start():jd.find("\n", requirement.end()) if "\n" in jd[requirement.end():] else requirement.end()+150]
    if re.search(r"equivalent|related field|or similar|or relevant experience|or equivalent", line, re.I):
        return None, "Alternative qualification allowed; verify JD"
    if re.search(r"ph\.?d", quote, re.I):
        compatible = bool(re.search(r"ph\.?d|doctorate", education, re.I))
    else:
        compatible = bool(re.search(r"b\.?tech|b\.?e\.?\b|computer science|engineering", education, re.I))
    return (100 if compatible else 0), ("Mandatory degree appears compatible" if compatible else "Explicit degree requirement may not match resume; review")

def responsibility_fit(family, role_evidence, resume):
    # Compare responsibility phrases against documented work/project evidence, not book learning.
    corpus = " ".join(t for _, t in evidence_corpus(resume))
    if not role_evidence:
        return None
    pattern = RESPONSIBILITIES.get(family)
    if not pattern:
        return None
    hits = {m.group(0).lower() for m in re.finditer(pattern, corpus, re.I)}
    if not hits:
        return 0
    matched = sum(any(contains(t, r) or contains(r, t) for t in hits) for r in role_evidence)
    # Same family with different wording is partial, not exact evidence.
    return round(35 + 65 * matched / len(role_evidence))

def visibility(job, result):
    title = str(job.get("title") or "")
    jd = str(job.get("descriptionText") or "")
    score = result.get("score")
    required = result.get("experience", {}).get("min")
    years = result.get("candidate_years")
    if NON_TARGET_FUNCTION.search(title) and not TARGET_TITLE_WORDS.search(title):
        return "excluded", "Title belongs to a non-analytics function"
    if not jd.strip():
        return "review", "Job description unavailable"
    if result.get("role") == "Other" or not TECH_SIGNALS.search(jd):
        return "excluded", "No clear target-role technical responsibilities"
    if EXCLUDED_TITLE.search(title):
        return "review", "Description has target responsibilities; verify the title's function or seniority"
    if required is not None and (required >= 5 or (years is not None and required - years > 1.5)):
        return "excluded", "Experience requirement substantially exceeds profile"
    if result.get("education_fit") == 0:
        return "review", "Check mandatory educational eligibility"
    if score is None or result.get("role_confidence") == "low":
        return "review", "Insufficient evidence for confident matching"
    if required is not None and years is not None and required > years:
        return ("stretch", "Experience requirement above profile") if score >= 50 else ("excluded", "Low match and experience gap")
    if score >= 70:
        return "recommended", "Strong profile match"
    if score >= 50:
        return "stretch", "Relevant role with skill or experience gaps"
    return "excluded", "Low profile match"

@lru_cache(maxsize=4096)
def _cached_match(job_json, resume_json, month):
    return _match(json.loads(job_json), json.loads(resume_json))

def match(job, resume):
    from datetime import date
    # Cache depends on content, resume version and experience month.
    payload = {k: job.get(k) for k in ("title", "descriptionText", "semantic_analysis")}
    return _cached_match(json.dumps(payload, sort_keys=True), json.dumps(resume, sort_keys=True), date.today().strftime("%Y-%m"))

def _match(job, resume):
    title, jd = str(job.get("title") or ""), str(job.get("descriptionText") or "")
    family, role_evidence, role_confidence = role_details(title, jd)
    semantic = job.get("semantic_analysis") or {}
    if semantic.get("role") in {*RESPONSIBILITIES, "Other"} and semantic.get("evidence") and all(q in jd for q in semantic["evidence"]):
        family, role_evidence, role_confidence = semantic["role"], semantic["evidence"], "medium"
    experience = experience_details(jd)
    result = {"role": family, "score": None, "priority": "unrated", "reason": "Resume or job details unavailable",
              "experience": experience, "role_evidence": role_evidence, "role_confidence": role_confidence}
    if not resume or not jd.strip():
        tier, reason = visibility(job, result)
        return {**result, "visibility": tier, "visibility_reason": reason}
    evidence = "\n".join(t for _, t in evidence_corpus(resume))
    rows = keyword_rows(title, jd)
    fit = coverage(rows, evidence + "\n" + skills_text(resume))
    if fit is None:
        tier, reason = visibility(job, result)
        return {**result, "visibility": tier, "visibility_reason": reason}
    interest = min(100, 50 * sum(bool(re.search(p, jd, re.I)) for p in INTERESTS))
    responsibilities = responsibility_fit(family, role_evidence, resume)
    education, education_reason = education_fit(jd, resume)
    # Explicit minimum experience: use resume dates, not learning material.
    from backend.services.applicant_profile import profile_from_resume
    required = experience["min"]
    years = profile_from_resume(resume).total_experience_years()
    exp_fit = None if required is None or years is None else 100 if years >= required else round(100 * years / max(required, 1))
    factors = {"skills": (35, fit), "responsibilities": (25, responsibilities), "experience": (15, exp_fit), "interests": (15, interest), "education": (10, education)}
    known = [(w, v) for w, v in factors.values() if v is not None]
    score = round(sum(w * v for w, v in known) / sum(w for w, v in known))
    if required is not None and years is not None and years < required:
        score = min(score, 69)
    if family == "Other":
        score = min(score, 49)
    if role_confidence == "low":
        score = min(score, 69)
    if len(rows) < 5:
        score = min(score, 84)
    if education == 0:
        score = min(score, 69)
    priority = "very_high" if score >= 85 else "high" if score >= 70 else "medium" if score >= 50 else "low"
    result = {**result, "score": score, "priority": priority, "skills_coverage": fit,
            "responsibility_fit": responsibilities, "experience_fit": exp_fit, "education_fit": education,
            "education_reason": education_reason, "score_weights": {k: w for k, (w, v) in factors.items() if v is not None},
            "interest_alignment": interest, "candidate_years": years,
            "matched_skills": [k for k in rows if contains(evidence + "\n" + skills_text(resume), k)],
            "missing_skills": [k for k in rows if not contains(evidence + "\n" + skills_text(resume), k)],
            "reason": "Estimated relevance based on known evidence; unavailable factors are not scored."}
    tier, reason = visibility(job, result)
    if tier == "excluded":
        result["priority"] = "low"
    elif tier in {"review", "stretch"}:
        result["priority"] = "medium" if score >= 50 else "low"
    return {**result, "visibility": tier, "visibility_reason": reason, "analysis_method": "AI-assisted" if semantic.get("evidence") and family == semantic.get("role") else "deterministic"}
