"""Hosted dashboard resume tailoring (HOSTED_TAILORING=true): off by default, stateless, Technical Skills only."""
from __future__ import annotations

import base64
import io
import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.config import reset_settings_cache
from backend.dashboard import app
from tests.conftest import FIX, _configure, job

BASE_URL = "https://dashboard.example.run.app"


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    _configure(tmp_path, [job("growth-1", "https://example.wd3.myworkdayjobs.com/x"),
                          {**job("no-jd", "https://example.wd3.myworkdayjobs.com/y"), "descriptionText": ""}])
    # The resume reaches the container only as a mounted secret file; the private dir starts empty.
    secret = tmp_path / "secret" / "base_resume.json"
    secret.parent.mkdir()
    shutil.copy(FIX / "test_resume.json", secret)
    (tmp_path / "private" / "base_resume.json").unlink()
    monkeypatch.setenv("HOSTED_TAILORING", "true")
    monkeypatch.setenv("HOSTED_RESUME_FILE", str(secret))
    reset_settings_cache()
    with TestClient(app, base_url=BASE_URL) as client:
        yield client, tmp_path
    for key in ("HOSTED_TAILORING", "HOSTED_RESUME_FILE"):
        os.environ.pop(key, None)
    reset_settings_cache()


def test_tailoring_is_off_unless_enabled(tmp_path):
    _configure(tmp_path, [job("growth-1", "https://example.wd3.myworkdayjobs.com/x")])
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/features").json() == {"tailoring": False}
        assert client.post("/api/tailor", json={"job_id": "growth-1"}).status_code == 404


def test_tailor_returns_pdf_and_changes_only_skills(hosted):
    client, tmp = hosted
    assert client.get("/api/features").json() == {"tailoring": True}
    r = client.post("/api/tailor", json={"job_id": "growth-1"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["file_name"] == "AshaTester_Acme_DA.pdf"
    assert d["llm_used"] is False
    pdf = base64.b64decode(d["pdf_base64"])
    assert pdf.startswith(b"%PDF")
    assert "ASHA" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text().upper()
    base = json.loads((FIX / "test_resume.json").read_text())
    assert d["skills_before"] == base["skills"]
    assert not list((tmp / "private").glob("generated_resumes/**/*.pdf"))  # nothing kept on the server


def test_tailor_refuses_unknown_jobs_missing_jd_and_cross_site(hosted):
    client, _ = hosted
    assert client.post("/api/tailor", json={"job_id": "nope"}).status_code == 404
    assert client.post("/api/tailor", json={"job_id": "no-jd"}).status_code == 422
    r = client.post("/api/tailor", json={"job_id": "growth-1"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_missing_resume_secret_gives_clear_error(hosted):
    client, tmp = hosted
    (tmp / "private" / "base_resume.json").unlink()
    r = client.post("/api/tailor", json={"job_id": "growth-1"})
    assert r.status_code == 503
    assert "base resume" in r.json()["detail"]


def test_confirmed_extra_requires_job_keyword(hosted, tmp_path):
    client, _ = hosted
    path = tmp_path / "jobs.json"
    # Use the configured feed location, not a hard-coded fixture path.
    from backend.config import get_settings
    path = get_settings().path(get_settings().jobs_file)
    jobs = json.loads(path.read_text())
    jobs[0]["descriptionText"] = "Required: Python and Kubernetes."
    path.write_text(json.dumps(jobs))
    jid = jobs[0]["id"]
    preview = client.post("/api/tailor", json={"job_id": jid, "preview": True})
    assert preview.status_code == 200
    assert "Kubernetes" in preview.json()["missing"]
    rejected = client.post("/api/tailor", json={"job_id": jid, "selected_add": ["Kubernetes"]})
    assert rejected.status_code == 422
    accepted = client.post("/api/tailor", json={"job_id": jid, "confirmed_extra": ["Kubernetes"]})
    assert accepted.status_code == 200, accepted.text
    assert "Kubernetes" in accepted.json()["added"]
    assert accepted.json()["confirmed_extra"] == ["Kubernetes"]
