"""Retries, rate limiting, source states and the newer adapters of the job collector."""
import io
import json
import urllib.parse
from datetime import date, timedelta
from urllib.error import HTTPError, URLError

import pytest

from collector import collector


class Response(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body.encode() if isinstance(body, str) else body)
        self.status = status


def http_error(url, code, headers=None):
    return HTTPError(url, code, "error", headers or {}, io.BytesIO(b"<html>challenge</html>"))


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(collector, "PAUSE", 0)
    monkeypatch.setattr(collector, "RETRY_BACKOFF", (0.0, 0.0))
    monkeypatch.setattr(collector, "CHALLENGE_BACKOFF", (0.0, 0.0))
    monkeypatch.setattr(collector, "_challenge_spent", {})
    monkeypatch.setattr(collector, "_rate_next", {})


def test_transient_server_errors_are_retried(monkeypatch):
    calls = []

    def urlopen(request, **_):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise http_error(request.full_url, 503)
        return Response('{"ok": true}')

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    assert collector.get_json("https://example.test/api") == {"ok": True}
    assert len(calls) == 3


def test_network_errors_are_retried_then_raised(monkeypatch):
    calls = []

    def urlopen(request, **_):
        calls.append(1)
        raise URLError("timed out")

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    with pytest.raises(URLError):
        collector.http("https://example.test/api")
    assert len(calls) == 3


def test_source_specific_retry_status(monkeypatch):
    responses = iter([http_error("u", 403), Response('{"jobsList": []}')])

    def urlopen(request, **_):
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    assert collector.http("https://example.test/x", retry_statuses={403}) == (200, '{"jobsList": []}')


def test_403_is_not_retried_by_default(monkeypatch):
    calls = []

    def urlopen(request, **_):
        calls.append(1)
        raise http_error(request.full_url, 403)

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    assert collector.http("https://example.test/x")[0] == 403
    assert len(calls) == 1


def test_cloudflare_challenge_is_bounded_and_never_solved(monkeypatch):
    calls = []

    def urlopen(request, **_):
        calls.append(request.full_url)
        raise http_error(request.full_url, 403, {"cf-mitigated": "challenge"})

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    with pytest.raises(collector.Blocked, match="challenge"):
        collector.http("https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/site/jobs", body={})
    assert len(calls) == 3


def test_challenge_recovers_after_wait(monkeypatch):
    responses = iter([http_error("u", 429, {"cf-mitigated": "challenge"}), Response('{"total": 0}')])

    def urlopen(request, **_):
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    assert collector.get_json("https://acme.wd1.myworkdayjobs.com/x", {}) == {"total": 0}


def test_challenge_budget_is_shared_by_rate_group(monkeypatch):
    monkeypatch.setattr(collector, "CHALLENGE_BACKOFF", (5.0, 5.0))
    monkeypatch.setattr(collector, "CHALLENGE_BUDGET", 5.0)
    monkeypatch.setattr(collector.time, "sleep", lambda seconds: None)
    calls = []

    def urlopen(request, **_):
        calls.append(request.full_url)
        raise http_error(request.full_url, 429, {"cf-mitigated": "challenge"})

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    with pytest.raises(collector.Blocked):
        collector.http("https://first.wd1.myworkdayjobs.com/x")
    with pytest.raises(collector.Blocked):
        collector.http("https://second.wd5.myworkdayjobs.com/x")
    # One budgeted wait for the first tenant; the second tenant fails fast once the group budget is spent.
    assert len(calls) == 3


def test_retry_after_is_honoured_for_plain_rate_limits(monkeypatch):
    waits = []
    monkeypatch.setattr(collector.time, "sleep", waits.append)
    responses = iter([http_error("u", 429, {"Retry-After": "7"}), Response("{}")])

    def urlopen(request, **_):
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    assert collector.get_json("https://api.example.test/x") == {}
    assert 7.0 in waits


def test_workday_tenants_share_one_rate_group():
    assert collector.rate_group("a.wd1.myworkdayjobs.com")[0] == collector.rate_group("b.wd5.myworkdayjobs.com")[0]
    assert collector.rate_group("api.lever.co") == ("api.lever.co", collector.DEFAULT_INTERVAL)


def test_workday_posted_hint():
    today = date.today()
    assert collector.workday_posted_hint("Posted Today") == today.isoformat()
    assert collector.workday_posted_hint("Posted Yesterday") == (today - timedelta(days=1)).isoformat()
    assert collector.workday_posted_hint("Posted 3 Days Ago") == (today - timedelta(days=3)).isoformat()
    assert collector.workday_posted_hint("Posted 30+ Days Ago") == (today - timedelta(days=31)).isoformat()
    assert collector.workday_posted_hint(None) is None


def test_old_workday_postings_skip_detail_requests(monkeypatch, tmp_path):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": [{"name": "Acme", "type": "workday", "host": "acme.wd1.myworkdayjobs.com"}]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    details = []

    def adapter(company):
        for hint in (collector.workday_posted_hint("Posted 30+ Days Ago"), collector.workday_posted_hint("Posted Today")):
            yield {"title": "Data Analyst", "location": "Mumbai, India", "reqId": hint, "postedDate": None,
                   "postedHint": hint, "applyLink": f"https://x/{hint}",
                   "detail": lambda hint=hint: details.append(hint) or {"postedDate": hint, "descriptionText": "x"}}

    monkeypatch.setattr(collector, "ADAPTERS", {"workday": adapter})
    status = collector.collect(7)
    assert len(details) == 1
    assert status["Acme"]["kept"] == 1 and status["Acme"]["state"] == "ok"


def test_oracle_finder_values_are_url_encoded(monkeypatch):
    urls = []

    def get_json(url, *args, **kwargs):
        urls.append(url)
        assert " " not in url
        if "expand=locationsFacet" in url:
            return {"items": [{"locationsFacet": []}]}
        raise AssertionError("no locations expected")

    monkeypatch.setattr(collector, "get_json", get_json)
    list(collector.oracle({"host": "x.oraclecloud.com", "site": "CX_1", "search_terms": ["Remote India"]}))
    assert "keyword=Remote%20India" in urls[0]


def test_oracle_detail_quotes_requisition_id(monkeypatch):
    seen = []
    monkeypatch.setattr(collector, "get_json", lambda url, *a, **k: seen.append(url) or {"items": []})
    assert collector.oracle_detail("https://x/api", "CX_1", "123")["open"] is False
    assert 'Id=%22123%22' in seen[0] and '"' not in seen[0]


@pytest.mark.parametrize("st, state", [
    ({"type": "none", "listed": 0, "kept": 0, "error": "no portal"}, "unconfigured"),
    ({"type": "smartrecruiters", "listed": 0, "kept": 0, "error": None}, "empty"),
    ({"type": "workday", "listed": 27, "kept": 2, "error": "blocked: HTTP 429"}, "partial"),
    ({"type": "workday", "listed": 0, "kept": 0, "error": "blocked: HTTP 429"}, "blocked"),
    ({"type": "oracle", "listed": 0, "kept": 0, "error": "InvalidURL: x"}, "failed"),
    ({"type": "lever", "listed": 5, "kept": 1, "error": None}, "ok"),
    ({"type": "lever", "listed": 5, "kept": 1, "error": None, "detail_errors": 2}, "partial"),
    ({"type": "lever", "listed": 0, "kept": 0, "error": "skipped after host was blocked"}, "skipped"),
    ({"type": "lever", "listed": 0, "kept": 0, "error": "x", "disabled": True}, "disabled"),
])
def test_source_state(st, state):
    assert collector.source_state(st) == state


def test_coverage_never_counts_empty_or_partial_as_successful():
    statuses = {name: {**st, "state": collector.source_state(st)} for name, st in {
        "Visa": {"type": "smartrecruiters", "listed": 0, "kept": 0, "error": None},
        "P&G": {"type": "workday", "listed": 27, "kept": 2, "error": "blocked: HTTP 429"},
        "NIQ": {"type": "smartrecruiters", "listed": 85, "kept": 16, "error": None},
        "Jio": {"type": "none", "listed": 0, "kept": 0, "error": "none"},
    }.items()}
    cov = collector.coverage(statuses)
    assert cov["successful"] == 1 and cov["configured"] == 3 and cov["unconfigured"] == 1
    assert cov["empty"] == 1 and cov["partial"] == 1 and cov["failed"] == 2 and cov["total"] == 4


def test_disabled_candidates_are_not_collected(monkeypatch, tmp_path):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": [{"name": "Candidate", "type": "lever", "slug": "c", "enabled": False}]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "ADAPTERS", {"lever": lambda c: pytest.fail("should not run")})
    status = collector.collect(7)
    assert status["Candidate"]["state"] == "disabled"


def test_deadline_skips_remaining_companies(monkeypatch, tmp_path):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": [{"name": "Late", "type": "lever", "slug": "c"}]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "ADAPTERS", {"lever": lambda c: pytest.fail("should not run")})
    status = collector.collect(7, deadline=-1)
    assert status["Late"]["state"] == "skipped" and "budget" in status["Late"]["error"]


BARCLAYS = '''<div class="list-item"><a href="/job/pune/data-analyst/13015/1" class="job-title--link" data-job-id="1">
<strong>Data Analyst</strong></a><div class="job-location"> Pune, India</div></div>
<div class="list-item"><a href="/job/mumbai/quant-analyst/13015/2" data-job-id="2"><strong>Quant Analyst</strong></a>
<div class="job-location">Mumbai, India</div></div>'''
LEGACY = '''<li><a href="/en/job/mumbai/insights-manager/34155/9" data-job-id="9"><h2>Insights Manager</h2>
<span class="job-location">Mumbai, Maharashtra</span></a></li>'''


def test_radancy_results_parse_site_variants():
    assert collector.radancy_results(BARCLAYS) == [
        ("/job/pune/data-analyst/13015/1", "Data Analyst", "Pune, India"),
        ("/job/mumbai/quant-analyst/13015/2", "Quant Analyst", "Mumbai, India")]
    assert collector.radancy_results(LEGACY) == [("/en/job/mumbai/insights-manager/34155/9", "Insights Manager", "Mumbai, Maharashtra")]


def test_radancy_path_prefix(monkeypatch):
    urls = []
    monkeypatch.setattr(collector, "get_json", lambda url, **k: urls.append(url) or {"results": BARCLAYS})
    jobs = list(collector.radancy({"host": "search.jobs.example", "path_prefix": "", "search_terms": ["Pune"]}))
    assert urls[0].startswith("https://search.jobs.example/search-jobs/results?")
    assert [j["applyLink"] for j in jobs] == ["https://search.jobs.example/job/pune/data-analyst/13015/1",
                                              "https://search.jobs.example/job/mumbai/quant-analyst/13015/2"]


def test_phenom_pages_india_results(monkeypatch):
    bodies = []
    pages = [{"refineSearch": {"status": 200, "totalHits": 3, "data": {"jobs": [
        {"jobId": "R1", "title": "Data Scientist", "location": "Pune, India", "postedDate": "2026-11-20T00:00:00.000+0000"},
        {"jobId": "R2", "title": "Analyst", "city": "Bengaluru", "location": "D3 Blue Tech 4120"}]}}},
        {"refineSearch": {"status": 200, "totalHits": 3, "data": {"jobs": [{"jobId": "R3", "title": "BI Analyst", "location": "Mumbai"}]}}}]

    def get_json(url, body=None, **kwargs):
        bodies.append(body)
        return pages[len(bodies) - 1]

    monkeypatch.setattr(collector, "get_json", get_json)
    jobs = list(collector.phenom({"host": "careers.example.com", "locale": "in/en", "page_id": "page9"}))
    assert [j["reqId"] for j in jobs] == ["R1", "R2", "R3"]
    assert jobs[0]["postedDate"] == "2026-11-20"
    assert "Bengaluru" in jobs[1]["location"]
    assert jobs[0]["applyLink"] == "https://careers.example.com/in/en/job/R1"
    assert bodies[0]["selected_fields"] == {"country": ["India"]} and bodies[1]["from"] == 2
    assert bodies[0]["lang"] == "en_in" and bodies[0]["pageId"] == "page9"


def test_phenom_detail_reads_embedded_job(monkeypatch):
    ddo = {"jobDetail": {"data": {"job": {"description": "<p>Build models</p>", "postedDate": "2026-11-01T00:00:00Z",
                                          "location": "Mumbai, India"}}}}
    page = f"<script>phApp.ddo = {json.dumps(ddo)}; phApp.experimentData = {{}};</script>"
    monkeypatch.setattr(collector, "http", lambda url, **k: (200, page))
    det = collector.phenom_detail("https://careers.example.com/in/en/job/R1")
    assert det == {"postedDate": "2026-11-01", "descriptionText": "Build models", "location": "Mumbai, India", "open": True}


AVATURE = '''<article class="article article--result 1"><h3><a class="link" href="https://careers.example.com/en_GB/careers/JobDetail/Data-Scientist/179061"> Data Scientist </a></h3>
<div class="article__header__text__subtitle"> Bengaluru, Karnataka, India </div></article>'''


def test_avature_listing(monkeypatch):
    pages = iter([(200, AVATURE), (200, "<p>No results</p>")])
    monkeypatch.setattr(collector, "http", lambda url, **k: next(pages))
    jobs = list(collector.avature({"host": "careers.example.com", "search_terms": ["Bengaluru"]}))
    assert [(j["title"], j["location"], j["reqId"]) for j in jobs] == [("Data Scientist", "Bengaluru, Karnataka, India", "179061")]


def test_lever_eu_host(monkeypatch):
    urls = []
    monkeypatch.setattr(collector, "get_json", lambda url, **k: urls.append(url) or [])
    list(collector.lever({"slug": "tomtom", "api_host": "api.eu.lever.co"}))
    assert urls == ["https://api.eu.lever.co/v0/postings/tomtom?mode=json"]


def test_bofa_reads_all_jobs_in_one_request_and_retries_403(monkeypatch):
    calls = []
    monkeypatch.setattr(collector, "get_json", lambda url, **k: calls.append((url, k)) or {"jobsList": [], "totalMatches": 0})
    list(collector.bofa({"host": "careers.example.com"}))
    url, kwargs = calls[0]
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["start"] == ["0"] and int(query["rows"][0]) >= 3000
    assert kwargs["retry_statuses"] == {403} and len(calls) == 1


def test_bofa_short_answer_is_reported(monkeypatch):
    job = {"postingTitle": "Data Analyst", "city": "Mumbai", "country": "India", "jcrURL": "/job/1", "jobRequisitionId": "1"}
    monkeypatch.setattr(collector, "get_json", lambda url, **k: {"jobsList": [job], "totalMatches": 5})
    gen = collector.bofa({"host": "careers.example.com"})
    assert next(gen)["reqId"] == "1"
    with pytest.raises(RuntimeError, match="1 of 5"):
        next(gen)


def test_config_is_consistent():
    companies = json.load(open(collector.CONFIG))["companies"]
    names = [c["name"] for c in companies]
    assert len(names) == len(set(names))
    for c in companies:
        kind = c.get("type")
        assert kind == "none" or kind in collector.ADAPTERS, c["name"]
        if kind == "none":
            assert c.get("reason"), c["name"]
        if kind in {"workday"}:
            assert {"host", "tenant", "site"} <= set(c), c["name"]
        if kind in {"phenom", "radancy", "avature", "oracle", "sf_rss", "icims", "paradox", "eightfold"}:
            assert c.get("host"), c["name"]
        if c.get("verified"):
            assert kind != "none", c["name"]


def test_workday_tenants_share_one_lane_but_skip_only_the_blocked_host(monkeypatch, tmp_path):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": [
        {"name": "A", "type": "workday", "host": "a.wd1.myworkdayjobs.com"},
        {"name": "A2", "type": "workday", "host": "a.wd1.myworkdayjobs.com"},
        {"name": "B", "type": "workday", "host": "b.wd5.myworkdayjobs.com"},
    ]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    order = []

    def adapter(company):
        order.append(company["name"])
        if company["name"] == "A":
            raise collector.Blocked("HTTP 429 (challenge)")
        yield from ()

    monkeypatch.setattr(collector, "ADAPTERS", {"workday": adapter})
    status = collector.collect(7, workers=4)
    assert order == ["A", "B"]
    assert status["A"]["state"] == "blocked" and status["A2"]["state"] == "skipped" and status["B"]["state"] == "empty"
