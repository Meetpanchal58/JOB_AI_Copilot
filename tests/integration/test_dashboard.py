from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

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
    jobs = [{"id": "fixture-1", "company": "Example", "title": "Analytics role", "location": "Mumbai"},
            {"id": "other-city", "location": "Pune", "city": "Mumbai"},
            {"id": "remote", "location": "Remote India"},
            {"id": "unspecified"}]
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
    assert [job["id"] for job in dashboard.get("/api/feed/jobs").json()] == ["fixture-1"]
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


def choose_hosted_filters(page, field, *labels):
    trigger = page.locator("#" + field)
    panel = page.locator(f"#{field}-choices")
    if not panel.is_visible():
        trigger.click()
    for label in labels:
        panel.get_by_role("checkbox", name=label, exact=True).click()
    page.keyboard.press("Escape")


@pytest.mark.e2e
def test_dashboard_filters_collected_roles_and_links_to_local_app(dashboard, tmp_path):
    # The browser runs in UTC while the feed has already rolled over to the next Mumbai date.
    now = datetime(2026, 12, 4, 19, tzinfo=UTC)
    today = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
    jobs = [
        {"id": "growth role", "company": "Acme", "title": "Growth Analyst", "descriptionText": "Design A/B tests",
         "location": "Mumbai or Pune", "postedDate": today.isoformat(), "target": True},
        {"id": "reporting", "company": "Globex", "title": "Reporting Analyst", "descriptionText": "Credit risk dashboards",
         "areas": ["bi"], "location": "Navi Mumbai", "postedDate": (today - timedelta(days=2)).isoformat()},
        {"id": "pricing", "title": "Pricing Analyst", "location": "Thane", "firstSeen": today.isoformat(), "postedDate": (today - timedelta(days=10)).isoformat()},
        {"id": "previous-day", "title": "Research Analyst", "location": "Mumbai",
         "postedDate": (today - timedelta(days=1)).isoformat()},
        {"id": "six-days", "title": "Technical Analyst", "location": "Mumbai",
         "postedDate": (today - timedelta(days=6)).isoformat()},
        {"id": "seven-days", "title": "Operations Analyst", "location": "Mumbai",
         "postedDate": (today - timedelta(days=7)).isoformat()},
        {"id": "undated", "title": "Undated analyst", "location": "Mumbai", "firstSeen": today.isoformat()},
        {"id": "forecasting", "title": "Forecasting Analyst", "location": "Pune",
         "postedDate": (today - timedelta(days=20)).isoformat()},
    ]
    (tmp_path / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=_CHROMIUM or None)
        page = browser.new_page(timezone_id="UTC")
        page.clock.set_fixed_time(now)

        def serve(route):
            response = dashboard.get(route.request.url)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route("https://dashboard.example.run.app/**", serve)
        page.goto("https://dashboard.example.run.app/")
        cards = page.locator("#feed article")
        expect(cards).to_have_count(0)  # no resume in this fixture; recommended stays empty
        choose_hosted_filters(page, "relevance", "All collected roles")
        expect(cards).to_have_count(4)
        expect(page.locator("#role-count")).to_have_text("4 listings")
        expect(page.get_by_role("link", name="Open in local app")).to_have_count(0)
        for label, count in [("Today", 1), ("Since yesterday", 2), ("Last 3 days", 3),
                             ("Last 7 days", 4), ("All dates", 7)]:
            choose_hosted_filters(page, "date", "All dates")
            if label != "All dates":
                choose_hosted_filters(page, "date", label)
            expect(cards).to_have_count(count)
        choose_hosted_filters(page, "date", "Today", "Last 3 days")
        expect(cards).to_have_count(3)
        choose_hosted_filters(page, "date", "All dates")
        choose_hosted_filters(page, "role", "Product / Growth Analyst")
        expect(cards).to_have_count(1)
        choose_hosted_filters(page, "role", "All roles")
        choose_hosted_filters(page, "priority", "Not rated")
        expect(cards).to_have_count(7)
        expect(page.get_by_text("Posting date unknown", exact=False)).to_have_count(1)
        undated = cards.filter(has_text="Undated analyst")
        undated.get_by_role("button", name="Job description").click()
        dialog = page.get_by_role("dialog", name="Undated analyst")
        expect(dialog.get_by_label("Job description")).to_contain_text("no saved description")
        dialog.get_by_role("button", name="Close").click()
        expect(dialog).to_be_hidden()
        expect(page.locator("#city")).to_have_count(0)
        cards.first.get_by_role("button", name="Mark as applied").click()
        expect(cards).to_have_count(6)
        page.locator("#applications").click()
        expect(cards).to_have_count(1)
        page.reload()
        page.locator("#applications").click()
        expect(cards).to_have_count(1)
        cards.first.get_by_role("button", name="Move back to feed").click()
        expect(cards).to_have_count(0)
        browser.close()


@pytest.mark.e2e
@pytest.mark.parametrize("width", [390, 1280])
def test_dashboard_facets_follow_scope_and_feed_refresh(dashboard, tmp_path, monkeypatch, width):
    from backend.services import personalized_match

    monkeypatch.setattr(personalized_match, "match", lambda job, _: job["fixture_match"])
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    recent = today.isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    older = (today - timedelta(days=10)).isoformat()

    def job(company, location, role, visibility, priority, score, posted=recent, **fields):
        return {
            "id": company, "company": company, "title": company + " vacancy", "location": location,
            "postedDate": posted, "descriptionText": "Review business requirements.",
            "applyLink": "https://careers.example.test/jobs/" + company,
            "fixture_match": {"role": role, "visibility": visibility, "priority": priority, "score": score},
            **fields,
        }

    acme = job("Acme", "Thane and Pune", "BA", "recommended", "high", 80, target=True)
    acme["fixture_match"]["experience"] = {"min": 2, "max": 5, "label": "2–5 years"}
    beacon = job("Beacon", "Mumbai", "Data Engineer", "recommended", "very_high", 97, yesterday)
    beacon["fixture_match"]["experience"] = {"min": 3, "max": None, "label": "3+ years"}
    stretch = job("Cobalt", "Andheri", "DA", "stretch", "medium", 60)
    old = job("Dune", "Vashi", "ML Engineer", "recommended", "low", 40, older)
    closed = job("Closed", "Mumbai", "AI Engineer", "recommended", "high", 80, status="closed")
    expired = job("Expired", "Thane", "AI Engineer", "recommended", "high", 80, closingDate=(today - timedelta(days=2)).isoformat())
    feed = tmp_path / "jobs.json"
    feed.write_text(json.dumps([acme, beacon, stretch, old, closed, expired]), encoding="utf-8")
    origin = "https://dashboard.example.run.app"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=_CHROMIUM or None)
        page = browser.new_page(timezone_id="UTC", viewport={"width": width, "height": 860})

        def serve(route):
            response = dashboard.get(route.request.url)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route(origin + "/**", serve)
        page.goto(origin + "/")
        cards = page.locator("#feed article")
        count = page.locator("#role-count")
        company = page.locator("#company-choices")
        # The default view is Recommended + stretch; narrow it to Recommended for the facet checks below.
        expect(count).to_have_text("3 listings")
        expect(page.locator("#relevance-selection")).to_have_text("2 selected")
        choose_hosted_filters(page, "experience", "1 to under 3 years", "3 to under 5 years")
        expect(cards).to_have_count(2)
        choose_hosted_filters(page, "company", "Acme")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("2–5 years")
        choose_hosted_filters(page, "company", "All companies")
        choose_hosted_filters(page, "experience", "All experience")
        choose_hosted_filters(page, "experience", "Not specified")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Cobalt vacancy")
        choose_hosted_filters(page, "experience", "All experience")
        choose_hosted_filters(page, "relevance", "Stretch roles")
        expect(count).to_have_text("2 listings")
        expect(company.locator("label")).to_have_text(["All companies", "Acme", "Beacon", "Cobalt", "Dune"])
        expect(page.locator("#role-choices label")).to_have_text(["All roles", "Business Analyst", "Data Engineer"])
        expect(page.locator("#priority-choices label")).to_have_text(["All priorities", "Very high", "High"])
        expect(page.locator("#feed-scope")).to_contain_text("2 closed or past deadline")
        expect(page.locator("#feed-scope")).to_contain_text("1 outside this relevance view")
        expect(cards.first).to_contain_text("Acme vacancy")
        page.get_by_role("button", name="Best match").click()
        expect(cards.first).to_contain_text("Beacon vacancy")
        first = cards.first
        first.get_by_role("button", name="Job description").click()
        dialog = page.get_by_role("dialog", name="Beacon vacancy")
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label("Job description")).to_have_text("Review business requirements.")
        expect(dialog.get_by_role("link", name="Open employer page")).to_have_attribute(
            "href", "https://careers.example.test/jobs/Beacon"
        )
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(first.get_by_role("link", name="Apply on company site")).to_have_attribute(
            "href", "https://careers.example.test/jobs/Beacon"
        )
        choose_hosted_filters(page, "company", "Acme", "Beacon")
        expect(cards).to_have_count(2)
        choose_hosted_filters(page, "company", "Beacon")
        choose_hosted_filters(page, "role", "Data Engineer")
        expect(cards).to_have_count(0)
        expect(count).to_have_text("0 listings")
        expect(page.get_by_text("No roles match these filters.")).to_be_visible()
        page.get_by_role("button", name="Reset filters").click()
        expect(cards).to_have_count(3)
        expect(page.locator("#relevance-selection")).to_have_text("2 selected")
        choose_hosted_filters(page, "relevance", "All collected roles")
        expect(company.locator("label")).to_have_text(["All companies", "Acme", "Beacon", "Cobalt", "Dune"])
        choose_hosted_filters(page, "date", "All dates")
        expect(company.locator("label").last).to_have_text("Dune")
        page.locator("#company").click()
        page.get_by_role("searchbox", name="Find a company").fill("dun")
        expect(company.get_by_role("checkbox", name="Acme")).to_be_hidden()
        choose_hosted_filters(page, "company", "Dune")
        page.locator("#company").click()
        page.get_by_role("searchbox", name="Find a company").clear()
        page.keyboard.press("Escape")

        # Replace the jobs file without changing the metadata, as can happen between cloud object writes.
        echo = job("Echo", "Powai", "PA", "recommended", "medium", 70)
        feed.write_text(json.dumps([acme, echo]), encoding="utf-8")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(company.locator("label")).to_have_text(["All companies", "Acme", "Echo"])
        expect(page.locator("#company-selection")).to_have_text("All companies")
        expect(count).to_have_text("2 listings")
        choose_hosted_filters(page, "company", "Acme")
        feed.write_text(json.dumps([acme]), encoding="utf-8")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(company.locator("label")).to_have_text(["All companies", "Acme"])
        expect(page.locator("#company-selection")).to_have_text("Acme")
        expect(count).to_have_text("1 listing")

        feed.write_text("{broken", encoding="utf-8")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#runline")).to_contain_text("Showing the last loaded listings")
        expect(cards).to_have_count(1)
        feed.write_text("[]", encoding="utf-8")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.get_by_text("The feed has no open listings.")).to_be_visible()
        expect(company.locator("label")).to_have_text(["All companies"])
        expect(count).to_have_text("0 listings")
        browser.close()


@pytest.mark.e2e
@pytest.mark.parametrize("hosted", [True, False])
def test_feed_filters_unverified_listings_until_official_confirmation(env, hosted):
    from backend.main import app as local_app

    today = datetime.now(UTC).date().isoformat()
    open_job = {"id": "official", "title": "Official analyst", "location": "Mumbai", "postedDate": today}
    pending = {**open_job, "id": "indexed", "title": "Indexed analyst", "status": "open",
               "listingProvenance": "apify", "liveStatusUnverified": True, "detailPending": True}
    origin = "https://dashboard.example.run.app" if hosted else "http://localhost:8000"
    status_selector = "#status" if hosted else "#filter-status"

    with TestClient(app if hosted else local_app, base_url=origin) as client, sync_playwright() as playwright:
        env.set_jobs([open_job, pending])
        browser = playwright.chromium.launch(executable_path=_CHROMIUM or None)
        page = browser.new_page(timezone_id="UTC")

        def serve(route):
            response = client.get(route.request.url, headers=route.request.headers)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route(origin + "/**", serve)
        page.goto(origin + ("/" if hosted else "/index.html"))
        if hosted:
            choose_hosted_filters(page, "relevance", "All collected roles")
        cards = page.locator("#feed article")
        status = page.locator(status_selector)
        if hosted:
            expect(page.locator("#status-selection")).to_have_text("Open")
        else:
            expect(status).to_have_value("open")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Official analyst")
        if hosted:
            choose_hosted_filters(page, "status", "Open", "Unverified")
        else:
            status.select_option("unverified")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Indexed analyst")
        expect(cards.first.get_by_text("Unverified", exact=True)).to_be_visible()
        if hosted:
            choose_hosted_filters(page, "status", "Open")
        else:
            status.select_option("")
        expect(cards).to_have_count(2)

        env.set_jobs([open_job, {**open_job, "id": "indexed", "title": "Indexed analyst"}])
        page.reload()
        if hosted:
            choose_hosted_filters(page, "relevance", "All collected roles")
        if not hosted:
            status.select_option("open")
        expect(cards).to_have_count(2)
        expect(cards.get_by_text("Unverified", exact=True)).to_have_count(0)
        if hosted:
            choose_hosted_filters(page, "status", "Open", "Unverified")
        else:
            status.select_option("unverified")
        expect(cards).to_have_count(0)
        browser.close()


@pytest.mark.e2e
def test_local_app_preselects_dashboard_listing(env):
    from backend.main import app as local_app

    env.set_jobs([{
        "id": "growth role", "company": "Example", "title": "Growth Analyst",
        "descriptionText": "Design A/B tests with Python and SQL.", "location": "Mumbai",
        "postedDate": "2020-01-01", "source": "greenhouse", "applyLink": "https://example.test/apply",
    }, {
        "id": "undated local role", "company": "Example", "title": "Undated local analyst",
        "location": "Mumbai", "firstSeen": datetime.now(UTC).date().isoformat(),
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
        expect(page.locator("#feed article").filter(has_text="Growth Analyst").get_by_role("button", name="Auto Apply")).to_be_visible()
        page.locator("#lt").get_by_role("button", name="Tailor resume to this job").click()
        expect(page.get_by_role("link", name="Download PDF")).to_be_visible()
        expect(page.locator("#feed article").filter(has_text="Growth Analyst")).to_contain_text("Shortlist estimate")
        page.locator("#filter-fit").select_option("unrated")
        expect(page.locator("#feed article").filter(has_text="Growth Analyst")).to_have_count(0)
        page.locator("#filter-fit").select_option("")
        page.locator("#filter-date").select_option("3")
        expect(page.locator("#feed article")).to_have_count(0)
        page.locator("#filter-date").select_option("")
        expect(page.locator("#feed article").filter(has_text="Undated local analyst")).to_have_count(1)
        browser.close()


def test_manual_refresh_unconfigured(dashboard, monkeypatch):
    monkeypatch.delenv("FEED_REFRESH_PROJECT", raising=False)
    assert dashboard.get("/api/feed/refresh-status").json() == {"configured": False, "running": False}
    response = dashboard.post("/api/feed/refresh", headers={"origin": "https://dashboard.example.run.app"})
    assert response.status_code == 503


def test_manual_refresh_starts_one_execution(dashboard, monkeypatch):
    import backend.dashboard as module

    monkeypatch.setenv("FEED_REFRESH_PROJECT", "demo-project")
    calls = []
    state = {"running": False}

    def cloud_job(method, suffix="", job="job-ai-feed-refresh"):
        calls.append((method, suffix))
        if method == "GET":
            last = {"name": "executions/1"} if state["running"] else {"name": "executions/0", "completionTime": "t"}
            return {"executions": [last]}
        state["running"] = True
        return {"name": "operations/1"}

    monkeypatch.setattr(module, "_cloud_job", cloud_job)
    origin = {"origin": "https://dashboard.example.run.app"}
    assert dashboard.post("/api/feed/refresh", headers={"origin": "https://evil.example"}).status_code == 403
    assert dashboard.post("/api/feed/refresh").status_code == 403
    assert dashboard.post("/api/feed/refresh", headers=origin).json() == {"accepted": True, "running": True, "mode": "full", "operation": "operations/1"}
    status = dashboard.get("/api/feed/refresh-status").json()
    assert status["configured"] and status["running"] and status["execution"] == "executions/1"
    # A second click while the job runs does not start another execution.
    assert dashboard.post("/api/feed/refresh", headers=origin).json() == {"accepted": False, "running": True}
    assert [c for c in calls if c[0] == "POST"] == [("POST", ":run")]


def test_manual_refresh_prefers_quick_job_and_waits_for_either(dashboard, monkeypatch):
    import backend.dashboard as module

    monkeypatch.setenv("FEED_REFRESH_PROJECT", "demo-project")
    monkeypatch.setenv("FEED_QUICK_JOB", "job-ai-feed-refresh-quick")
    running = {"job-ai-feed-refresh": False, "job-ai-feed-refresh-quick": False}
    posts = []

    def cloud_job(method, suffix="", job="job-ai-feed-refresh"):
        if method == "GET":
            done = {"name": job + "/executions/0", "completionTime": "t"}
            return {"executions": [{"name": job + "/executions/1"} if running[job] else done]}
        posts.append(job)
        running[job] = True
        return {"name": "operations/1"}

    monkeypatch.setattr(module, "_cloud_job", cloud_job)
    origin = {"origin": "https://dashboard.example.run.app"}
    assert dashboard.get("/api/feed/refresh-status").json()["mode"] == "quick"
    assert dashboard.post("/api/feed/refresh", headers=origin).json()["mode"] == "quick"
    assert posts == ["job-ai-feed-refresh-quick"]
    # A scheduled full run in progress also blocks a manual click, so two runs never publish together.
    running["job-ai-feed-refresh-quick"] = False
    running["job-ai-feed-refresh"] = True
    assert dashboard.post("/api/feed/refresh", headers=origin).json() == {"accepted": False, "running": True}
    assert posts == ["job-ai-feed-refresh-quick"]


def test_manual_refresh_falls_back_when_quick_job_is_missing(dashboard, monkeypatch):
    import backend.dashboard as module
    from fastapi import HTTPException

    monkeypatch.setenv("FEED_REFRESH_PROJECT", "demo-project")
    monkeypatch.setenv("FEED_QUICK_JOB", "job-ai-feed-refresh-quick")
    posts = []

    def cloud_job(method, suffix="", job="job-ai-feed-refresh"):
        if job.endswith("quick"):
            raise HTTPException(503, "missing")
        if method == "GET":
            return {"executions": [{"name": "executions/0", "completionTime": "t"}]}
        posts.append(job)
        return {"name": "operations/1"}

    monkeypatch.setattr(module, "_cloud_job", cloud_job)
    origin = {"origin": "https://dashboard.example.run.app"}
    assert dashboard.post("/api/feed/refresh", headers=origin).json()["mode"] == "full"
    assert posts == ["job-ai-feed-refresh"]
