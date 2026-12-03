"""LinkedIn (python-jobspy) source: mocked client only, no request reaches LinkedIn."""
import json

import pytest

from collector import linkedin_jobspy as li

JD_OK = "You will build pricing dashboards in Tableau and write SQL. Experience: 2-4 years in analytics."
JD_SENIOR = "Lead the analytics function. Requires 8+ years of experience in data science."


def config(**overrides):
    base = li.load_config()
    base.update(overrides)
    return base


def row(job_id, title="Data Analyst", company="General Mills", location="Mumbai Metropolitan Region",
        posted="2026-12-02", **extra):
    return {"id": str(job_id), "title": title, "company": company, "location": location, "is_remote": False,
            "date_posted": posted, "job_url": f"https://www.linkedin.com/jobs/view/{job_id}", "description": None,
            "job_level": None, **extra}


class FakeClient:
    def __init__(self, pages=None, details=None, search_errors=None):
        self.pages = pages or {}
        self.detail_pages = details or {}
        self.search_errors = list(search_errors or [])
        self.searches, self.detail_calls = [], []

    def search(self, term, location, company_ids, hours_old, results):
        self.searches.append((term, location, tuple(company_ids), hours_old, results))
        error = self.search_errors.pop(0) if self.search_errors else None
        if isinstance(error, Exception):
            raise error
        return list(self.pages.get(term, [])), error

    def details(self, job_id):
        self.detail_calls.append(job_id)
        value = self.detail_pages.get(job_id, ({"description": JD_OK, "job_level": "associate"}, None))
        return value


@pytest.fixture
def sleeps():
    return []


def run(client, sleeps, cfg=None, feed=(), registry=None, today="2026-12-03"):
    import datetime as dt

    return li.collect(config=cfg or config(), feed_jobs=list(feed), client=client, sleep=sleeps.append,
                      registry={"General Mills": True, "IDFC First Bank": False} if registry is None else registry,
                      today=dt.date.fromisoformat(today))


def test_batches_every_company_id_with_each_term_and_paces_requests(sleeps):
    cfg = config()
    client = FakeClient()
    roles, status = run(client, sleeps, cfg)
    batches = -(-len(cfg["company_ids"]) // cfg["company_batch_size"])
    assert len(client.searches) == batches * len(cfg["search_terms"])
    searched_ids = {i for _, _, ids, _, _ in client.searches for i in ids}
    assert searched_ids == set(cfg["company_ids"])
    assert all(len(ids) <= cfg["company_batch_size"] for _, _, ids, _, _ in client.searches)
    assert {results for *_, results in client.searches} == {cfg["pages_per_term"] * 10}
    assert {(loc, hours) for _, loc, _, hours, _ in client.searches} == {("Mumbai, India", 168)}
    # One pause before every request but the first, each within the 3-5 s window.
    assert len(sleeps) == len(client.searches) - 1 and all(3 <= s <= 5 for s in sleeps)
    assert status["state"] == "empty" and roles == []


def test_maps_to_feed_stub_and_applies_filters_and_dedupe(sleeps):
    pages = {"data analyst": [
        row(1, "Senior Data Analyst - Pricing"),
        row(2, "Data Analyst", company="IDFC FIRST Bank", location="Mumbai, Maharashtra, India"),
        row(3, "Data Engineer"),                                   # NOT-list
        row(4, "Analytics Intern"),                                # NOT-list
        row(5, "Data Analyst", location="Bengaluru, Karnataka, India"),  # outside scope
        row(6, "Business Analyst", company="Infosys"),             # IT services
        row(7, "Director, Analytics"),                             # seniority
        row(8, "Data Scientist (Remote)", location="India"),       # India remote
        row(9, "Lead Data Scientist"),                             # too senior by JD
        row(10, "Data Analyst", posted="2026-11-01"),              # older than the window
    ], "business analyst": [row(1, "Senior Data Analyst - Pricing")]}  # same LinkedIn id again
    details = {"9": ({"description": JD_SENIOR, "job_level": "mid-senior level"}, None)}
    feed = [{"company": "IDFC First Bank", "title": "Data Analyst", "source": "ripplehire", "reqId": "R1"}]
    roles, status = run(FakeClient(pages, details), sleeps, config(search_terms=["data analyst", "business analyst"],
                                                                   company_ids=[1, 2]), feed=feed)
    by_id = {r["reqId"]: r for r in roles}
    assert set(by_id) == {"li-1", "li-8"}
    first = by_id["li-1"]
    assert first == {
        "company": "General Mills", "target": True, "title": "Senior Data Analyst - Pricing",
        "location": "Mumbai Metropolitan Region", "city": "Mumbai", "postedDate": "2026-12-02", "closingDate": None,
        "reqId": "li-1", "applyLink": "https://www.linkedin.com/jobs/view/1", "descriptionText": JD_OK,
        "source": "LinkedIn", "linkedinCompany": "General Mills", "experience": "2-4 yrs",
        "detailCheckedAt": first["detailCheckedAt"],
    }
    assert by_id["li-8"]["remoteIndia"] is True and by_id["li-8"]["workMode"] == "Remote"
    assert status["duplicates"] == 1 and status["listed"] == 10 and status["kept"] == 2
    assert status["state"] == "ok" and status["robots_exception"] == "approved by Meet on 2026-12-03"


def test_backs_off_on_429_then_stops_as_partial_without_raising(sleeps):
    limited = "response status code 429 (blocked: use a proxy)"
    client = FakeClient({"data analyst": [row(1)]}, search_errors=[None, limited, limited, limited])
    cfg = config(search_terms=["data analyst", "business analyst", "data scientist"], company_ids=[1])
    roles, status = run(client, sleeps, cfg)
    assert status["state"] == "partial" and status["error"].startswith("blocked: HTTP 429")
    assert status["rate_limited"] == 3
    assert [s for s in sleeps if s >= 60] == cfg["backoff_seconds"]
    assert [term for term, *_ in client.searches] == ["data analyst"] + ["business analyst"] * 3
    assert [r["reqId"] for r in roles] == ["li-1"]


def test_429_before_any_listing_is_blocked_not_an_exception(sleeps):
    limited = "response status code 429"
    roles, status = run(FakeClient(search_errors=[limited] * 5), sleeps, config(company_ids=[1]))
    assert roles == [] and status["state"] == "blocked"


def test_429_on_job_pages_keeps_rows_with_pending_description(sleeps):
    limited = ({}, "job 2: response status code 429")
    client = FakeClient({"data analyst": [row(1), row(2), row(3)]}, details={"2": limited})
    roles, status = run(client, sleeps, config(search_terms=["data analyst"], company_ids=[1]))
    assert client.detail_calls == ["1", "2", "2", "2"]  # no page read after the 429s
    assert [r.get("detailPending", False) for r in roles] == [False, True, True]
    assert status["state"] == "partial" and "job pages" in status["error"]


def test_unexpected_client_error_is_reported_not_raised(sleeps):
    roles, status = run(FakeClient(search_errors=[RuntimeError("boom")]), sleeps, config(company_ids=[1]))
    assert roles == [] and status["state"] == "failed" and "boom" in status["error"]


def test_known_linkedin_description_is_reused(sleeps):
    feed = [{"company": "General Mills", "title": "Data Analyst", "source": "LinkedIn", "reqId": "li-1",
             "descriptionText": JD_OK, "detailCheckedAt": "2026-12-03T01:00:00+00:00"}]
    client = FakeClient({"data analyst": [row(1)]})
    roles, _ = run(client, sleeps, config(search_terms=["data analyst"], company_ids=[1]), feed=feed)
    assert client.detail_calls == [] and roles[0]["descriptionText"] == JD_OK


def test_disabled_or_unapproved_source_makes_no_requests(sleeps):
    client = FakeClient()
    _, status = run(client, sleeps, config(enabled=False))
    assert status["state"] == "disabled"
    _, status = run(client, sleeps, config(robots_exception={"approved": False}))
    assert status["state"] == "blocked" and client.searches == []


def test_proxy_comes_only_from_the_env_var(monkeypatch, sleeps):
    made = []

    class Recorder(FakeClient):
        def __init__(self, delay, proxy):
            super().__init__()
            made.append((delay, proxy))

    monkeypatch.setattr(li, "JobspyLinkedIn", Recorder)
    monkeypatch.delenv(li.PROXY_ENV, raising=False)
    li.collect(config=config(company_ids=[1], search_terms=["x"]), sleep=sleeps.append, registry={})
    monkeypatch.setenv(li.PROXY_ENV, "http://proxy.example:8080")
    li.collect(config=config(company_ids=[1], search_terms=["x"]), sleep=sleeps.append, registry={})
    assert made == [((3, 5), None), ((3, 5), "http://proxy.example:8080")]


def test_experience_range_reads_the_smallest_requirement():
    assert li.experience_range("2-4 years of experience") == (2, 4)
    assert li.experience_range("Minimum 5+ yrs experience; 3 years in SQL experience") == (3, None)
    assert li.experience_range("We were founded 50 years ago") is None


def test_refresh_publishes_linkedin_roles_into_the_bucket(monkeypatch):
    pytest.importorskip("google.cloud.storage")
    from tests.unit.test_refresh_cloud_feed import Bucket
    from tools import refresh_linkedin_feed as runner

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    existing = [{"id": "niq_1", "company": "NIQ", "title": "Data Analyst", "location": "Mumbai", "reqId": "1",
                 "applyLink": "https://x/1", "status": "open", "source": "smartrecruiters"}]
    bucket.blob("jobs.json").upload_from_string(json.dumps(existing))
    bucket.blob("meta.json").upload_from_string(json.dumps(
        {"ranAt": "old", "sources": {"NIQ": {"type": "smartrecruiters", "state": "ok", "listed": 1, "kept": 1,
                                             "in_cities": 1, "error": None}}}))
    role = {"company": "General Mills", "target": True, "title": "Data Scientist (Remote)", "location": "India",
            "city": "Mumbai", "postedDate": "2026-12-02", "closingDate": None, "reqId": "li-9",
            "applyLink": "https://www.linkedin.com/jobs/view/9", "descriptionText": JD_OK, "source": "LinkedIn",
            "workMode": "Remote", "remoteIndia": True}
    status = {"type": "linkedin_jobspy", "listed": 1, "in_cities": 1, "kept": 1, "error": None, "state": "ok",
              "separate_job": True}
    seen = {}

    def collect(feed_jobs):
        seen["feed"] = feed_jobs
        return [role], status

    assert runner.refresh_linkedin(bucket, collect=collect) == status
    assert [job["reqId"] for job in seen["feed"]] == ["1"]
    jobs = json.loads(bucket.store["jobs.json"][0])
    assert {job["reqId"] for job in jobs} == {"1", "li-9"}  # India-remote row kept by the feed builder
    meta = json.loads(bucket.store["meta.json"][0])
    assert meta["sources"]["LinkedIn"]["state"] == "ok" and meta["sources"]["NIQ"]["state"] == "ok"
    assert meta["linkedin"]["newCount"] == 1 and meta["ranAt"] != "old"
    assert json.loads(bucket.store["refresh-lease.json"][0]) == {"expires_at": 0}


def test_refresh_waits_for_a_busy_lease_then_gives_up(monkeypatch):
    pytest.importorskip("google.cloud.storage")
    import time

    from tests.unit.test_refresh_cloud_feed import Bucket
    from tools import refresh_linkedin_feed as runner

    bucket = Bucket()
    bucket.blob("refresh-lease.json").upload_from_string(json.dumps({"expires_at": time.time() + 3600}))
    waits = []
    monkeypatch.setattr(runner, "LEASE_WAIT_ATTEMPTS", 3)
    result = runner.refresh_linkedin(bucket, collect=lambda feed_jobs: pytest.fail("no collection"),
                                     sleep=waits.append)
    assert result is None and waits == [runner.LEASE_WAIT_SECONDS] * 2


def test_full_refresh_keeps_the_linkedin_source_record():
    pytest.importorskip("google.cloud.storage")
    from tools import refresh_cloud_feed as refresh

    sources = {"NIQ": {"state": "ok"}}
    refresh._keep_separate_sources(sources, {"LinkedIn": {"state": "partial", "separate_job": True},
                                             "Old": {"state": "ok"}})
    assert set(sources) == {"NIQ", "LinkedIn"}
