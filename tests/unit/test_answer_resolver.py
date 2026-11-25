import datetime as dt
import json
from pathlib import Path

from backend.agents.answer_resolver import Context, resolve_answers
from backend.database import repositories as repo
from backend.llm.provider import set_provider
from backend.schemas.forms import FieldOption, FormField
from backend.services import answer_memory
from backend.services.applicant_profile import load_profile
from tests.fakes import FakeLLM

FIX = Path(__file__).parent.parent / "fixtures"
JOB = {"company": "Acme", "title": "Data Analyst", "location": "Mumbai, India"}


def F(ref, label, type="text", required=True, options=(), value=None):
    return FormField(ref=ref, label=label, type=type, required=required, options=[FieldOption(label=o) for o in options],
                     current_value=value)


def ctx(explicit=None):
    return Context(load_profile(), json.loads((FIX / "test_resume.json").read_text()), JOB, explicit or {})


def by_ref(answers):
    return {a.ref: a for a in answers}


def test_priority_and_sources(env):
    env.update_profile(preferences__notice_period_days=30)
    fields = [F("f1-a", "First Name"), F("f2-a", "Email"), F("f3-a", "Notice period", "select",
              options=("Immediate", "15 days", "30 days", "60 days")), F("f4-a", "First Name")]
    out = by_ref(resolve_answers(fields, ctx({"f4-a": "Ash"}), use_llm=False))
    assert out["f1-a"].value == "Asha" and out["f1-a"].source == "profile"
    assert out["f2-a"].value == "asha.tester@example.com"
    assert out["f3-a"].value == "30 days" and out["f3-a"].review_required, "changing info is always flagged"
    assert out["f4-a"].value == "Ash" and out["f4-a"].source == "user", "your explicit answer wins"


def test_unknowns_and_sensitive_go_to_you(env):
    fields = [F("f1-a", "Expected CTC (LPA)"), F("f2-a", "Gender", "select", options=("Male", "Female")),
              F("f3-a", "Race / ethnicity", "select", required=False, options=("A", "B")),
              F("f4-a", "Describe your favourite dataset", "textarea"),
              F("f5-a", "I certify the information is true and correct", "checkbox"),
              F("f6-a", "Password", "password")]
    out = by_ref(resolve_answers(fields, ctx(), use_llm=False))
    assert out["f1-a"].status == "HUMAN_INPUT_REQUIRED", "salary unknown -> ask, never guess"
    assert out["f2-a"].status == "HUMAN_INPUT_REQUIRED" and out["f2-a"].sensitive
    assert out["f3-a"].status == "SKIP", "optional sensitive questions are left blank"
    assert out["f4-a"].status == "HUMAN_INPUT_REQUIRED"
    assert out["f5-a"].status == "DECLARATION"
    assert out["f6-a"].status == "CREDENTIAL"


def test_option_mismatch_is_not_guessed(env):
    env.update_profile(preferences__notice_period_days=45)
    out = resolve_answers([F("f1-a", "Notice period", "select", options=("Immediate", "30 days", "90 days"))], ctx(),
                          use_llm=False)
    assert out[0].status == "HUMAN_INPUT_REQUIRED"


def test_memory_context_rules(env):
    answer_memory.remember("Why do you want to join us?", "Strong data culture", company="Acme", scope_company=True)
    answer_memory.remember("Are you comfortable with rotational shifts?", "Yes")
    f1 = F("f1-a", "Why do you want to join us?", "textarea")
    f2 = F("f2-a", "Are you comfortable with rotational shifts?", "radio", options=("Yes", "No"))
    out = by_ref(resolve_answers([f1, f2], ctx(), use_llm=False))
    assert out["f1-a"].value == "Strong data culture" and out["f1-a"].source == "memory"
    assert out["f2-a"].value == "Yes"
    other = Context(load_profile(), None, {**JOB, "company": "Globex"})
    out = by_ref(resolve_answers([F("f1-a", "Why do you want to join us?", "textarea")], other, use_llm=False))
    assert out["f1-a"].status == "HUMAN_INPUT_REQUIRED", "company-scoped answers don't leak to other companies"


def test_volatile_memory_expires(env):
    m = answer_memory.remember("Current CTC in LPA", "9")
    assert m["sensitivity"] == "volatile" and m["expires_at"]
    out = resolve_answers([F("f1-a", "Current CTC in LPA")], ctx(), use_llm=False)
    assert out[0].value == "9" and out[0].review_required
    repo.update_memory(m["id"], expires_at=dt.datetime.utcnow() - dt.timedelta(days=1))
    out = resolve_answers([F("f1-a", "Current CTC in LPA")], ctx(), use_llm=False)
    assert out[0].status == "HUMAN_INPUT_REQUIRED"


def test_declarations_never_stored():
    import pytest
    with pytest.raises(ValueError):
        answer_memory.remember("I agree to the terms and conditions", "yes")


def test_llm_proposals_validated(env):
    fake = FakeLLM({"answer_resolution": {"answers": [
        {"ref": "f1-a", "status": "RESOLVED", "value": "Maybe", "evidence": "x"},  # not an option -> dropped
        {"ref": "f2-a", "status": "RESOLVED", "value": "Data Analyst at ShopCo", "evidence": "current_title"},
        {"ref": "f3-a", "status": "RESOLVED", "value": "Yes", "evidence": None},  # no evidence -> dropped
    ]}, "field_classification": {"items": []}})
    set_provider(fake)
    try:
        fields = [F("f1-a", "Do you enjoy SQL puzzles?", "radio", options=("Yes", "No")),
                  F("f2-a", "Summarise your most recent role in one line"),
                  F("f3-a", "Would you mentor juniors?", "radio", options=("Yes", "No")),
                  F("f4-a", "Expected CTC")]
        out = by_ref(resolve_answers(fields, ctx(), use_llm=True))
    finally:
        set_provider(None)
    assert out["f1-a"].status == "HUMAN_INPUT_REQUIRED"
    assert out["f2-a"].source == "llm" and out["f2-a"].review_required
    assert out["f3-a"].status == "HUMAN_INPUT_REQUIRED"
    assert out["f4-a"].status == "HUMAN_INPUT_REQUIRED"
    sent = " ".join(c["user"] for c in fake.calls)
    assert "Expected CTC" not in sent, "salary questions are never sent to the LLM"
    assert "asha.tester@example.com" not in sent and "9000000001" not in sent
