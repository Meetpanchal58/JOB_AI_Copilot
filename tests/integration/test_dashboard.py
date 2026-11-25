from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.config import reset_settings_cache
from backend.dashboard import app


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBS_FILE", str(tmp_path / "jobs.json"))
    reset_settings_cache()
    with TestClient(app, base_url="https://dashboard.example.run.app") as client:
        yield client
    reset_settings_cache()


def test_dashboard_only_serves_hosted_page_and_feed(dashboard, tmp_path):
    jobs = [{"id": "fixture-1", "company": "Example", "title": "Analytics role"}]
    meta = {"ranAt": "2026-11-25T12:00:00", "newCount": 1}
    (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    (tmp_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    page = dashboard.get("/")
    assert page.status_code == 200
    assert "<html data-hosted-feed>" in page.text
    assert 'src="assets/auto_apply.js"' not in page.text
    assert 'src="https://cdnjs.cloudflare.com' not in page.text
    assert page.headers["cache-control"] == "no-store"
    assert dashboard.get("/healthz").json() == {"ok": True}
    assert dashboard.get("/api/feed/jobs").json() == jobs
    assert dashboard.get("/api/feed/meta").json() == meta
    for path in ("/api/profile", "/api/applications", "/api/session", "/.env", "/private/base_resume.json"):
        assert dashboard.get(path).status_code == 404
    assert dashboard.post("/api/applications/start", json={"job_id": "fixture-1"}).status_code == 404


def test_dashboard_distinguishes_empty_from_unreadable_feed(dashboard, tmp_path):
    assert dashboard.get("/api/feed/jobs").json() == []
    assert dashboard.get("/api/feed/meta").json() == {}
    (tmp_path / "jobs.json").write_text("{broken", encoding="utf-8")
    assert dashboard.get("/api/feed/jobs").status_code == 503
    assert dashboard.get("/healthz").status_code == 200
