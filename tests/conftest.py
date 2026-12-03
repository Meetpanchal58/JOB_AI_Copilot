"""Test configuration: every test runs against temporary private storage, a synthetic resume, local mock ATS
portals and headless Chromium. No real portal is contacted and nothing real is submitted."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"

_CHROMIUM = os.environ.get("BROWSER_EXECUTABLE") or ("/opt/pw-browsers/chromium" if
                                                     Path("/opt/pw-browsers/chromium").exists() else "")


def _configure(tmp: Path, jobs: list[dict] | None = None) -> None:
    priv = tmp / "private"
    (priv).mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "test_resume.json", priv / "base_resume.json")
    jobs_file = tmp / "jobs.json"
    jobs_file.write_text(json.dumps(jobs or []))
    env = {
        "PRIVATE_DIR": str(priv), "DATABASE_URL": f"sqlite:///{priv}/applications.db",
        "CHECKPOINT_DB": str(priv / "checkpoints" / "graph.db"), "BROWSER_PROFILE_DIR": str(priv / "browser_profile"),
        "JOBS_FILE": str(jobs_file), "BROWSER_HEADLESS": "true", "ALLOW_LOCAL_TEST_PORTALS": "true",
        "LLM_MODEL": "", "OPENAI_API_KEY": "", "LLM_BASE_URL": "", "BROWSER_EXECUTABLE": _CHROMIUM,
        "MAX_BROWSER_ACTIONS": "300", "ACTION_TIMEOUT_MS": "5000", "NAVIGATION_TIMEOUT_MS": "15000", "SUBMIT_CONFIRM_SECONDS": "3",
    }
    os.environ.update(env)
    from backend.config import reset_settings_cache
    from backend.database.connection import reset_engine
    from backend.llm.provider import set_provider
    from backend.services import jobs as jobs_mod

    reset_settings_cache()
    reset_engine()
    set_provider(None)
    jobs_mod._load_jobs.cache_clear()
    jobs_mod._load_config.cache_clear()


@pytest.fixture(autouse=True)
def isolate_apify_credentials(monkeypatch):
    """Paid Actor calls must never inherit a developer or CI token in tests."""
    monkeypatch.delenv("APIFY_TOKEN", raising=False)


@pytest.fixture
def env(tmp_path):
    """Fresh private dir, database and settings. Returns a helper to write the jobs feed."""
    _configure(tmp_path)
    from backend.database.connection import init_db
    from backend.services.applicant_profile import bootstrap

    bootstrap()
    init_db()

    class Env:
        root = tmp_path
        private = tmp_path / "private"

        @staticmethod
        def set_jobs(jobs: list[dict]) -> None:
            (tmp_path / "jobs.json").write_text(json.dumps(jobs))
            from backend.services import jobs as jobs_mod
            jobs_mod._load_jobs.cache_clear()

        @staticmethod
        def update_profile(**changes) -> None:
            from backend.services.applicant_profile import load_profile, save_profile
            p = load_profile()
            data = p.model_dump()
            for k, v in changes.items():
                cur = data
                parts = k.split("__")
                for part in parts[:-1]:
                    cur = cur[part]
                cur[parts[-1]] = v
            from backend.schemas.profile import ApplicantProfile
            save_profile(ApplicantProfile.model_validate(data))

    return Env()


@pytest.fixture(scope="session")
def mock_portal():
    from tests.fixtures.mock_ats.server import MockServer

    srv = MockServer().start()
    yield srv
    srv.stop()


def job(job_id: str, url: str, company: str = "Acme", title: str = "Data Analyst", source: str | None = None,
        req: str | None = None, jd: str = "We need SQL, Python, Tableau and A/B testing. 2-5 years experience.") -> dict:
    return {"id": job_id, "company": company, "title": title, "applyLink": url, "reqId": req or job_id,
            "source": source, "descriptionText": jd, "location": "Mumbai, India", "status": "open"}
