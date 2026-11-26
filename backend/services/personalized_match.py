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
    ("DA", r"\b(?:data analy\w*|analytics|reporting analy\w*|insights? analy\w*|bi analyst|business intelligence)\b"),
)
INTERESTS = (
    r"experiment|causal|incrementality|a/b test|attribution|marketing mix",
    r"customer segmentation|churn|retention|customer lifetime value|funnel|product analytics",
    r"pricing|discount|revenue planning|forecast|recommendation|growth analytics",
    r"langgraph|langchain|agentic|generative ai|\bllm\b|\brag\b|retrieval|text.to.sql",
    r"machine learning|predictive model|ranking|model evaluation",
)

def role(title, jd):
    for name, pattern in ROLE_PATTERNS:
        if re.search(pattern, title, re.I):
            return name
    for name, pattern in ROLE_PATTERNS:
        if re.search(pattern, jd[:2500], re.I):
            return name
    return "Other"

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
    family = role(title, jd)
    result = {"role": family, "score": None, "priority": "unrated", "reason": "Resume or job details unavailable"}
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
    from backend.services.resume_match import EXPERIENCE
    required = EXPERIENCE.search(jd)
    years = profile_from_resume(resume).total_experience_years()
    if required and years is not None and years < float(required.group(1)):
        score = min(score, 59)
    if family == "Other":
        score = min(score, 59)
    priority = "very_high" if score >= 85 else "high" if score >= 70 else "medium" if score >= 50 else "low"
    return {"role": family, "score": score, "priority": priority,
            "reason": f"Verified keyword coverage {fit}%; interest overlap {interest}%. Not a hiring probability."}
