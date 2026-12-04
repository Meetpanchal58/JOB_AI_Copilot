from backend.services.personalized_match import role, experience_details, match

def test_role_from_responsibilities():
    assert role("Senior Associate", "Develop LLM applications. LangGraph and agent orchestration.") == "AI Engineer"
    assert role("Analyst, Commercial Analytics", "Revenue planning and commercial analytics") == "BA"
    assert role("Growth Analyst", "Product metrics and conversion funnel") == "PA"
    assert role("Software Engineer", "Model serving and model deployment") == "ML Engineer"

def test_experience_range():
    assert experience_details("Required: 2-4 years of experience")["label"] == "2–4 years"
    assert experience_details("Minimum 3+ years of experience")["min"] == 3
    assert experience_details("Founded 20 years ago")["min"] is None
    assert experience_details("Founded 20 years ago. Required: 2-4 years of experience.")["min"] == 2

def test_unrated_without_resume():
    result = match({"title": "Data Analyst", "descriptionText": "2 years of experience"}, None)
    assert result["score"] is None
    assert result["experience"]["min"] == 2


def test_visibility_rules():
    from backend.services.personalized_match import visibility
    good = {"title": "Data Scientist", "descriptionText": "Build Python machine learning models"}
    result = {"role": "Data Scientist", "role_confidence": "high", "score": 95, "experience": {"min": 2}, "candidate_years": 2.5}
    assert visibility(good, result)[0] == "recommended"
    assert visibility(good, {**result, "experience": {"min": 3}})[0] == "stretch"
    assert visibility(good, {**result, "experience": {"min": 8}})[0] == "excluded"
    assert visibility(good, {**result, "education_fit": 0})[0] == "review"
    assert visibility({**good, "title": "HR Analyst"}, result)[0] == "review"


def test_semantic_role_with_verbatim_evidence():
    jd = "Prepare financial statements and reconcile accounts. Python is desirable."
    result = match({"title": "Financial Analyst", "descriptionText": jd,
                    "semantic_analysis": {"role": "Other", "evidence": ["Prepare financial statements and reconcile accounts."]}}, None)
    assert result["role"] == "Other"
    assert result["visibility"] == "excluded"


def test_title_cannot_hide_missing_description_or_override_unrelated_work():
    from backend.services.personalized_match import visibility
    result = {"role": "Other", "score": 95, "experience": {"min": None}}
    assert visibility({"title": "HR Analyst", "descriptionText": ""}, result)[0] == "review"
    assert visibility({"title": "Data Analyst", "descriptionText": "Answer customer telephone calls."}, result)[0] == "excluded"


def test_non_analytics_function_titles_are_excluded_even_with_tech_words_in_the_jd():
    from backend.services.personalized_match import visibility
    jd = "Use SQL and dashboards to track portfolio exposure. Python is a plus."
    result = {"role": "DA", "role_confidence": "high", "score": 80, "experience": {"min": 2}, "candidate_years": 2.5}
    for title in ("Credit Risk Specialist", "RSK-Market Risk", "Operations Manager", "Treasury Executive"):
        assert visibility({"title": title, "descriptionText": jd}, result)[0] == "excluded", title
    for title in ("Credit Risk Analyst", "Market Risk Data Scientist", "Operations Research Scientist",
                  "Marketing Analytics Specialist"):
        assert visibility({"title": title, "descriptionText": jd}, result)[0] != "excluded", title
