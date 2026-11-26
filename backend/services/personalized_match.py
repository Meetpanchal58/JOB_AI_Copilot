"""Separate career interest, demonstrated fit and ATS keyword coverage."""
import re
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

def match(job, resume):
    title, jd = str(job.get("title") or ""), str(job.get("descriptionText") or "")
    family, role_evidence, role_confidence = role_details(title, jd)
    experience = experience_details(jd)
    result = {"role": family, "score": None, "priority": "unrated", "reason": "Resume or job details unavailable",
              "experience": experience, "role_evidence": role_evidence, "role_confidence": role_confidence}
    if not resume or not jd.strip():
        return result
    evidence = "\n".join(t for _, t in evidence_corpus(resume))
    rows = keyword_rows(title, jd)
    fit = coverage(rows, evidence + "\n" + skills_text(resume))
    if fit is None:
        return result
    interest = min(100, 50 * sum(bool(re.search(p, jd, re.I)) for p in INTERESTS))
    score = round(.85 * fit + .15 * interest)
    # Explicit minimum experience: use resume dates, not learning material.
    from backend.services.applicant_profile import profile_from_resume
    required = experience["min"]
    years = profile_from_resume(resume).total_experience_years()
    if required is not None and years is not None and years < required:
        score = min(score, 59)
    if family == "Other":
        score = min(score, 59)
    priority = "very_high" if score >= 85 else "high" if score >= 70 else "medium" if score >= 50 else "low"
    return {**result, "score": score, "priority": priority, "skills_coverage": fit,
            "interest_alignment": interest, "candidate_years": years,
            "matched_skills": [k for k in rows if contains(evidence + "\n" + skills_text(resume), k)],
            "missing_skills": [k for k in rows if not contains(evidence + "\n" + skills_text(resume), k)],
            "reason": "Estimated relevance based on resume skills, career interests and experience."}
