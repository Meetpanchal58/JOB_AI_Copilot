from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from backend.config import reset_settings_cache
from backend.dashboard import app
from tests.conftest import _CHROMIUM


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


@pytest.mark.e2e
def test_dashboard_filters_collected_roles_and_links_to_local_app(dashboard, tmp_path):
    today = datetime.now(UTC).date()
    jobs = [
        {"id": "growth role", "company": "Acme", "title": "Growth Analyst", "descriptionText": "Design A/B tests",
         "location": "Mumbai or Pune", "postedDate": today.isoformat(), "target": True},
        {"id": "reporting", "company": "Globex", "title": "Reporting Analyst", "descriptionText": "Credit risk dashboards",
         "areas": ["bi"], "location": "BLR", "postedDate": (today - timedelta(days=2)).isoformat()},
        {"id": "pricing", "title": "Pricing Analyst", "postedDate": (today - timedelta(days=10)).isoformat()},
        {"id": "forecasting", "title": "Forecasting Analyst", "location": "Pune",
         "postedDate": (today - timedelta(days=20)).isoformat()},
    ]
    (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=_CHROMIUM or None)
        page = browser.new_page(timezone_id="UTC")

        def serve(route):
            response = dashboard.get(route.request.url)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route("https://dashboard.example.run.app/**", serve)
        page.goto("https://dashboard.example.run.app/")
        cards = page.locator("#feed article")
        expect(cards).to_have_count(2)
        expect(page.locator("#role-count")).to_have_text("2 listings")
        expect(cards.first.get_by_role("link", name="Open in local app")).to_have_attribute(
            "href", "http://localhost:8000/index.html?job=growth+role"
        )
        for value, count in [("1", 1), ("3", 2), ("7", 2), ("14", 3), ("", 4)]:
            page.locator("#filter-date").select_option(value)
            expect(cards).to_have_count(count)
        page.locator("#filter-company").select_option("targets")
        expect(cards).to_have_count(1)
        page.locator("#filter-company").select_option("company:Globex")
        expect(cards.first).to_contain_text("Reporting Analyst")
        page.locator("#filter-company").select_option("")
        page.locator("#filter-title").select_option("Growth Analyst")
        expect(cards).to_have_count(1)
        page.locator("#filter-title").select_option("")

        page.locator("#filter-city").select_option("Pune")
        expect(cards).to_have_count(2)
        expect(cards.first).to_contain_text("Growth Analyst")
        page.locator("#specialty-summary").click()
        page.get_by_role("checkbox", name="Experimentation & causal").check()
        expect(cards).to_have_count(1)
        page.get_by_role("checkbox", name="Experimentation & causal").uncheck()
        page.locator("#specialty-summary").click()
        page.locator("#filter-city").select_option("Bengaluru")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Reporting Analyst")
        page.locator("#specialty-summary").click()
        page.get_by_role("checkbox", name="Fraud & risk").check()
        expect(cards).to_have_count(0)
        expect(page.locator("#feed")).to_contain_text("No roles match these filters")
        expect(page.locator("#filter-fit")).to_be_hidden()
        browser.close()


@pytest.mark.e2e
def test_local_app_preselects_dashboard_listing(env):
    from backend.main import app as local_app

    env.set_jobs([{
        "id": "growth role", "company": "Example", "title": "Growth Analyst",
        "descriptionText": "Design A/B tests with Python and SQL.", "location": "Pune",
        "postedDate": "2020-01-01", "source": "greenhouse", "applyLink": "https://example.test/apply",
    }])
    with TestClient(local_app, base_url="http://localhost:8000") as client, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=_CHROMIUM or None)
        page = browser.new_page()

        def serve(route):
            if not route.request.url.startswith("http://localhost:8000/"):
                route.abort()
                return
            response = client.request(route.request.method, route.request.url, headers=route.request.headers,
                                      content=route.request.post_data)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route("**/*", serve)
        page.goto("http://localhost:8000/index.html?job=growth+role")
        expect(page.locator("#picked")).to_contain_text("Growth Analyst")
        expect(page.locator("#filter-status")).to_have_value("open")
        expect(page.locator("#filter-date")).to_have_value("")
        expect(page.locator("#feed article").get_by_role("button", name="Auto Apply")).to_be_visible()
        page.locator("#lt").get_by_role("button", name="Tailor resume to this job").click()
        expect(page.get_by_role("link", name="Download PDF")).to_be_visible()
        expect(page.locator("#feed article")).to_contain_text("Shortlist estimate")
        page.locator("#filter-fit").select_option("unrated")
        expect(page.locator("#feed article")).to_have_count(0)
        browser.close()
