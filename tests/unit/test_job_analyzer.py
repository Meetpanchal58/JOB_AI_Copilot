from backend.agents.job_analyzer import analyze_job, deterministic_analysis
from backend.llm.provider import set_provider
from tests.fakes import FakeLLM

JD = """Data Analyst
Requirements:
- 2-4 years of experience
- Strong SQL and Python
Nice to have:
- Power BI
Hybrid role in Mumbai."""


def test_mandatory_vs_preferred():
    a = deterministic_analysis("Data Analyst", JD)
    k = {s.keyword: s.mandatory for s in a.skills}
    assert k["SQL"] and k["Python"] and not k["Power BI"]
    assert (a.min_years, a.max_years) == (2.0, 4.0) and a.work_mode == "hybrid"


def test_llm_cannot_invent_requirements(env):
    fake = FakeLLM({"job_analysis": {"skills": [
        {"keyword": "Kubernetes", "mandatory": True, "quote": "must know Kubernetes"},
        {"keyword": "Excel", "mandatory": False, "quote": "Strong SQL and Python"}]}})
    set_provider(fake)
    try:
        a = analyze_job("Data Analyst", JD)
    finally:
        set_provider(None)
    names = [s.keyword for s in a.skills]
    assert "Kubernetes" not in names
    assert "<untrusted>" in fake.calls[0]["user"]
