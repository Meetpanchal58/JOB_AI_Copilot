import copy
import json
from pathlib import Path

import pytest

from backend.agents.job_analyzer import deterministic_analysis
from backend.agents.resume_tailor import TailoringError, tailor_skills, validate_preservation
from backend.llm.provider import set_provider
from backend.services.resume_generator import pdf_text, render_pdf
from backend.services.resume_match import estimate, resume_skills
from backend.services.resume_service import build_original, build_tailored, is_allowed_upload
from tests.fakes import FakeLLM

FIX = Path(__file__).parent.parent / "fixtures"
BASE = json.loads((FIX / "test_resume.json").read_text())
BA_JD = """Business Analyst - Pricing
Requirements:
- Strong SQL and Python skills
- Tableau dashboards
- Experimentation and A/B testing experience
- Pricing analytics and commercial analytics
Preferred:
- Power BI or Looker exposure
- Redshift experience is a plus"""


def items(doc):
    return [i for s in doc["skills"] for i in s["items"]]


def test_resume_versions_do_not_overwrite_the_attachment(env):
    job = {"id": "app-1", "title": "Business Analyst", "company": "Example", "descriptionText": BA_JD}
    tailored = build_tailored(job, deterministic_analysis(job["title"], BA_JD))
    original = build_original(job)
    assert tailored["file_name"] == original["file_name"]
    assert tailored["file_path"] != original["file_path"]
    assert is_allowed_upload(tailored["file_path"], tailored["sha256"])


def test_resume_match_uses_skills_and_experience():
    skills = resume_skills(BASE)
    jd = "Requirements: SQL and Python. At least 3 years of relevant experience."
    assert estimate("Data Analyst", jd, skills, 36)["level"] == "high"
    assert estimate("Data Analyst", jd, skills, 35)["level"] == "low"
    assert estimate("Data Analyst", jd, skills, None)["level"] == "medium"
    assert estimate("Data Analyst", "Join our team.", skills, 36)["level"] == "unrated"


def test_spec_example_business_analyst(env):
    a = deterministic_analysis("Business Analyst, Pricing", BA_JD)
    assert a.role_family == "business_analyst"
    base = copy.deepcopy(BASE)
    tailored, report = tailor_skills(base, a, [], use_llm=False)
    assert base == BASE, "the base resume object is never modified"
    got = items(tailored)
    for keep in ("SQL", "Python", "Tableau", "A/B Testing", "Pricing Analysis", "AWS (Redshift, Fargate)"):
        assert keep in got
    for gone in ("PyTorch", "XGBoost", "LightGBM", "LangGraph", "RAG", "FAISS"):
        assert gone not in got and gone in report["removed_keywords"]
    assert "Commercial Analytics" in report["unsupported_keywords"], "not added without evidence or approval"
    assert "Power BI" in report["unsupported_keywords"] and "Power BI" not in got
    assert got.index("SQL") < got.index("Pandas"), "job-relevant skills come first"
    assert set(report) >= {"retained_keywords", "added_keywords", "removed_keywords", "unsupported_keywords",
                           "evidence_references"}


def test_approved_skill_is_added_with_reference(env):
    a = deterministic_analysis("Business Analyst", BA_JD)
    tailored, report = tailor_skills(BASE, a, ["Commercial Analytics"], use_llm=False)
    assert "Commercial Analytics" in items(tailored)
    assert any(e["keyword"] == "Commercial Analytics" and "approved" in e["reference"]
               for e in report["evidence_references"])


def test_evidence_backed_add(env):
    jd = "Data Scientist. Required: Python, SQL, customer segmentation and K-Means clustering, RFM analysis."
    a = deterministic_analysis("Data Scientist", jd)
    tailored, report = tailor_skills(BASE, a, [], use_llm=False)
    assert "Customer Segmentation" in report["added_keywords"]
    ev = next(e for e in report["evidence_references"] if e["keyword"] == "Customer Segmentation")
    assert ev["reference"].startswith("experience[0]") and "segmentation" in ev["quote"].lower()


def test_non_skill_sections_are_byte_identical(env):
    a = deterministic_analysis("Business Analyst", BA_JD)
    tailored, _ = tailor_skills(BASE, a, [], use_llm=False)
    for k in BASE:
        if k != "skills":
            assert json.dumps(BASE[k], sort_keys=True) == json.dumps(tailored[k], sort_keys=True), k


def test_validator_catches_tampering():
    t = copy.deepcopy(BASE)
    t["summary"] = "Senior Data Scientist with 8 years"
    assert validate_preservation(BASE, t, [], {"added_keywords": [], "evidence_references": []})
    t = copy.deepcopy(BASE)
    t["skills"][0]["items"].append("Snowflake")
    problems = validate_preservation(BASE, t, [], {"added_keywords": [], "evidence_references": []})
    assert any("Snowflake" in p for p in problems)
    t = copy.deepcopy(BASE)
    t["experience"][0]["bullets"][0]["text"] = "Ran 50 A/B tests"
    assert validate_preservation(BASE, t, [], {"added_keywords": [], "evidence_references": []})


def test_llm_suggestions_are_validated(env):
    jd = "Analyst. Required: SQL, Snowflake, Power BI, customer segmentation."
    fake = FakeLLM({"skills_tailor": {"add": [
        {"keyword": "Snowflake", "evidence": "Ran 5 homepage A/B tests"},  # quote doesn't show Snowflake: rejected
        {"keyword": "Power BI", "evidence": "invented quote that is not in the resume"},  # not in resume: rejected
        {"keyword": "customer segmentation", "evidence": "Built an RFM and K-Means customer segmentation pipeline"},
    ], "remove": [{"keyword": "SQL", "reason": "x"}], "order": []}})
    set_provider(fake)
    try:
        a = deterministic_analysis("Data Analyst", jd)
        tailored, report = tailor_skills(BASE, a, [], use_llm=True, jd_text=jd)
    finally:
        set_provider(None)
    got = [i.lower() for i in items(tailored)]
    assert "snowflake" not in got and "power bi" not in got
    assert "sql" in got, "SQL is never removed"
    assert "customer segmentation" in got


def test_empty_skills_raises():
    with pytest.raises(TailoringError):
        tailor_skills({**BASE, "skills": []}, deterministic_analysis("x", "SQL"), use_llm=False)


def test_pdf_one_page_and_text_extractable(tmp_path, env):
    a = deterministic_analysis("Business Analyst", BA_JD)
    tailored, _ = tailor_skills(BASE, a, [], use_llm=False)
    info = render_pdf(tailored, tmp_path / "t.pdf")
    assert info["pages"] == 1
    text = pdf_text(tmp_path / "t.pdf")
    assert "Ran 5 homepage A/B tests with pre-set sample sizes" in text.replace("\n", " ")
    assert "TECHNICAL SKILLS" in text and "PyTorch" not in text
