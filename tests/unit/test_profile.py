import datetime as dt
import json
from pathlib import Path

from backend.schemas.profile import ApplicantProfile, Employment
from backend.services import applicant_profile
from backend.services.applicant_profile import profile_from_resume, redacted_profile_for_llm

FIX = Path(__file__).parent.parent / "fixtures"


def test_profile_from_resume_fills_only_known_facts():
    p = profile_from_resume(json.loads((FIX / "test_resume.json").read_text()))
    assert (p.first_name, p.last_name) == ("Asha", "Tester")
    assert p.phone_country_code == "+91" and p.phone == "9000000001"
    assert p.current_employer == "ShopCo" and p.current_title == "Data Analyst"
    assert p.employment[0].start == "2024-05" and p.employment[0].current
    assert p.compensation.current_ctc_annual is None and p.preferences.notice_period_days is None
    assert p.education[0].in_progress and p.education[1].end_year == 2022


def test_experience_is_computed_not_claimed():
    p = ApplicantProfile(employment=[Employment(employer="A", title="DA", start="2024-05", current=True)])
    assert p.total_experience_years(dt.date(2026, 11, 25)) == 2.5
    p2 = ApplicantProfile(employment=[Employment(employer="A", title="DA", start="2020-01", end="2020-12"),
                                      Employment(employer="B", title="DA", start="2020-06", end="2021-05")])
    assert p2.total_experience_months(dt.date(2026, 1, 1)) == 17, "overlapping months are not double counted"


def test_llm_view_has_no_contact_details():
    p = profile_from_resume(json.loads((FIX / "test_resume.json").read_text()))
    view = json.dumps(redacted_profile_for_llm(p))
    for secret in ("asha.tester@example.com", "9000000001", "Asha", "Tester", "linkedin"):
        assert secret not in view


def test_legacy_migration_preserves_both_resumes_and_skips_mocks(env, monkeypatch):
    monkeypatch.setattr(applicant_profile, "ROOT", env.root)
    legacy = env.root / "web" / "config" / "base_resume.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text('{"name": "Legacy resume"}', encoding="utf-8")
    current = (env.private / "base_resume.json").read_bytes()

    applicant_profile.bootstrap()
    assert legacy.exists()

    applicant_profile.migrate_legacy_resume()
    assert not legacy.exists()
    assert (env.private / "base_resume.json").read_bytes() == current
    backup, = env.private.glob("legacy-base-resume-*.json")
    assert json.loads(backup.read_text(encoding="utf-8")) == {"name": "Legacy resume"}
