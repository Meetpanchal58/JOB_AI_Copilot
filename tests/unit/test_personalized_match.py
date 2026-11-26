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

def test_unrated_without_resume():
    result = match({"title": "Data Analyst", "descriptionText": "2 years of experience"}, None)
    assert result["score"] is None
    assert result["experience"]["min"] == 2
