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
    monkeypatch.setattr(collector, "RATE_STATE", {})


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
    assert len(calls) == 1
    with pytest.raises(collector.Blocked, match="cooldown"):
        collector.http(calls[0], body={})
    assert len(calls) == 1


def test_retry_after_date_and_long_cooldown_survive_restart(monkeypatch, tmp_path):
    import datetime as dt

    now = dt.datetime(2026, 12, 1, 5, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(collector, "_utcnow", lambda: now)
    monkeypatch.setattr(collector.time, "time", lambda: now.timestamp())
    url = "https://api.example.test/jobs"
    calls = []

    def limited(request, **_):
        calls.append(request.full_url)
        raise http_error(url, 429, {"Retry-After": "Tue, 01 Dec 2026 15:00:00 GMT"})

    monkeypatch.setattr(collector.urllib.request, "urlopen", limited)
    with pytest.raises(collector.Blocked, match="HTTP 429"):
        collector.http(url)
    path = tmp_path / "rate.json"
    collector.save_rate_state(path)
    collector.RATE_STATE.clear()
    collector.load_rate_state(path)
    assert collector.RATE_STATE["api.example.test"]["until"] == now.timestamp() + 36000
    with pytest.raises(collector.Blocked, match="cooldown"):
        collector.http(url)
    assert calls == [url]


def test_service_unavailable_honors_retry_after(monkeypatch):
    monkeypatch.setattr(collector.urllib.request, "urlopen",
                        lambda request, **_: (_ for _ in ()).throw(http_error(request.full_url, 503, {"Retry-After": "600"})))
    with pytest.raises(collector.Blocked, match="HTTP 503"):
        collector.http("https://jobs.example.test/list")
    assert collector.RATE_STATE["jobs.example.test"]["until"] > collector.time.time() + 595


def test_challenge_budget_is_shared_by_rate_group(monkeypatch):
    monkeypatch.setattr(collector, "CHALLENGE_BACKOFF", (5.0, 5.0))
    monkeypatch.setattr(collector, "CHALLENGE_BUDGET", 5.0)
    clock = [1000.0]
    monkeypatch.setattr(collector.time, "time", lambda: clock[0])
    monkeypatch.setattr(collector.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    calls = []

    def urlopen(request, **_):
        calls.append(request.full_url)
        raise http_error(request.full_url, 429)

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    with pytest.raises(collector.Blocked):
        collector.http("https://first.wd1.myworkdayjobs.com/x")
    with pytest.raises(collector.Blocked):
        collector.http("https://second.wd5.myworkdayjobs.com/x")
    # One budgeted wait for the first tenant; the second tenant fails fast once the group budget is spent.
    assert len(calls) == 3


def test_retry_after_is_honoured_for_plain_rate_limits(monkeypatch):
    waits = []
    monkeypatch.setattr(collector.time, "time", lambda: 1000 + sum(waits))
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


@pytest.mark.parametrize("total", [3, 4])
@pytest.mark.parametrize("unpaged_first", [False, True])
def test_radancy_country_board_reconciles_pagination(monkeypatch, total, unpaged_first):
    urls = []

    def http(url, **kwargs):
        urls.append(url)
        number = len(urls)
        cards = (BARCLAYS, LEGACY)[number - 1]
        return 200, (f'<section id="search-results" data-total-results="{total}" '
                     f'data-total-pages="2" data-current-page="{number}">{cards}</section>')

    monkeypatch.setattr(collector, "http", http)
    jobs = collector.radancy({"host": "search.jobs.example", "country_board": "/en/india",
                              "board_first_page_unpaged": unpaged_first})
    assert [next(jobs)["reqId"] for _ in range(3)] == ["1", "2", "9"]
    first = "https://search.jobs.example/en/india" + ("" if unpaged_first else "/1")
    assert urls == [first, "https://search.jobs.example/en/india/2"]
    if total == 3:
        assert list(jobs) == []
    else:
        with pytest.raises(ValueError, match="3 of 4"):
            next(jobs)


def test_peoplestrong_advances_by_returned_rows_and_checks_detail_dates(monkeypatch):
    host = "careers.peoplestrong.test"
    urls = []

    def get_json(url, body=None):
        urls.append(url)
        if "/jobs/" in url:
            number = len(urls)
            return {"totalRecords": 2, "response": [{"jobCode": f"J/{number}", "jobTitle": "Analyst",
                    "jobDetailUrl": f"https://{host}/job/detail/J_{number}", "jobPostedDate": "2026-11-27",
                    "locationHierarchyComplete": "India>Maharashtra>Mumbai"}]}
        return {"response": {"requisitionCode": "J/1", "CandidatePortalStartDate": "2026-11-26"}}

    monkeypatch.setattr(collector, "get_json", get_json)
    jobs = list(collector.peoplestrong({"host": host}))
    assert [job["reqId"] for job in jobs] == ["J/1", "J/2"]
    assert "offset=1" in urls[1]
    with pytest.raises(ValueError, match="posting dates disagree"):
        jobs[0]["detail"]()


@pytest.mark.parametrize("robots_delay, expected", [
    (None, [0, 0.5, 1.0, 1.5]),
    (2, [0, 2, 4, 6]),
])
def test_peoplestrong_paces_request_starts_and_honors_robots(monkeypatch, robots_delay, expected):
    from urllib.request import Request
    from urllib.robotparser import RobotFileParser

    robots = RobotFileParser()
    robots.parse(["User-agent: *"] + ([f"Crawl-delay: {robots_delay}"] if robots_delay else []))
    monkeypatch.setattr(collector, "read_robots", lambda *a, **kw: robots)
    monkeypatch.setattr(collector, "PAUSE", 1)
    clock = [0.0]
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(collector.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(collector, "pause", sleep)
    opener = collector.RobotsPolicy()
    origin = "https://bflcareers.peoplestrong.com"
    listing = collector.PEOPLESTRONG_LIST_PATH
    starts = []
    for path in (listing, "/api/cp/rest/altone/cp/job/J_1/v2", listing, "/job/detail/J_2"):
        opener.https_request(Request(origin + path))
        starts.append(clock[0])
        clock[0] += 0.2  # Time spent inside the request also counts toward pacing.
    assert starts == expected
    before = clock[0]
    opener.https_request(Request("https://hdfcergocareers.peoplestrong.com" + listing))
    assert clock[0] == before
    assert len(waits) == 3


def test_my_next_hire_requires_separate_publication_dates(monkeypatch):
    row = {"reqId": 42, "reqTitle": "Analyst", "location": "Mumbai", "approvedOn": "2026-10-01"}
    publications = [{"requisitionId": 42, "publishedOn": "2026-11-01"},
                    {"requisitionId": 42, "publishedOn": "2026-11-27"}]
    monkeypatch.setattr(collector, "get_json", lambda url, body: {"reqDetailsBOList": [row]}
                        if "reqlist" in url else {"data": {"careersJobPostingDatesList": publications}})
    config = {"host": "example.mynexthire.test", "career_url": "https://example.test/careers/"}
    assert list(collector.my_next_hire(config))[0]["postedDate"] == "2026-11-27"
    publications.clear()
    with pytest.raises(ValueError, match="0 of 1 jobs"):
        list(collector.my_next_hire(config))


def test_skima_requires_corroboration_for_empty_board(monkeypatch):
    root = 'http://www.sitemaps.org/schemas/sitemap/0.9'
    empty = 'Currently there are no job postings available.'
    sitemap = f'<urlset xmlns="{root}"></urlset>'
    monkeypatch.setattr(collector, "http", lambda url, **kwargs: (200, sitemap if url.endswith(".xml") else empty))
    config = {"host": "careers.example.test"}
    assert list(collector.skima(config)) == []
    sitemap = (f'<urlset xmlns="{root}"><url><loc>https://careers.example.test/'
               '957a708c-c02b-4d68-beab-777e800a7ee7</loc></url></urlset>')
    with pytest.raises(ValueError, match="inventories disagree"):
        list(collector.skima(config))


def test_check_one_preserves_structured_expiration(monkeypatch):
    page = ('<script type="application/ld+json">{"@type":"JobPosting",'
            '"title":"Analyst","validThrough":"2000-01-01"}</script>')
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    assert collector.check_one("https://careers.example.com/job/1") == (False, "validThrough passed")


def test_check_one_uses_public_detail_for_configured_smartrecruiters_routes(monkeypatch, tmp_path):
    config = tmp_path / "registry.json"
    config.write_text(json.dumps({"companies": [{"slug": "hmgroup", "public_board": "hm"}]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    urls = []

    def http(url, **kwargs):
        urls.append(url)
        return 410, ""

    monkeypatch.setattr(collector, "http", http)
    link = "https://jobs.smartrecruiters.com/HMGroup/123-title"
    assert collector.check_one(link) == (False, "official detail HTTP 410")
    assert urls == [link]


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


def test_bofa_reads_all_jobs_in_one_request(monkeypatch):
    calls = []
    monkeypatch.setattr(collector, "get_json", lambda url, **k: calls.append((url, k)) or {"jobsList": [], "totalMatches": 0})
    list(collector.bofa({"host": "careers.example.com"}))
    url, _ = calls[0]
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["start"] == ["0"] and int(query["rows"][0]) >= 3000
    assert len(calls) == 1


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
        if kind in {"phenom", "radancy", "avature", "oracle", "sf_rss", "icims", "paradox", "eightfold", "jibe"}:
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


def _workday_page(hints, total):
    return {"total": total, "jobPostings": [
        {"title": f"Data Analyst {i}", "locationsText": "Mumbai, India", "externalPath": f"/job/x_{h}_{i}",
         "postedOn": h} for i, h in enumerate(hints)]}


def test_workday_reads_india_newest_first_and_stops_at_window(monkeypatch):
    bodies = []
    pages = [_workday_page(["Posted Today"] * 20, 100), _workday_page(["Posted 30+ Days Ago"] * 20, 100)]

    def http(url, body=None, **kwargs):
        bodies.append(body)
        return 200, json.dumps(pages[len(bodies) - 1])

    monkeypatch.setattr(collector, "http", http)
    monkeypatch.setattr(collector, "PAUSE", 0)
    cutoff = (date.today() - timedelta(days=7)).isoformat()
    stubs = list(collector.workday({"host": "a.wd1.myworkdayjobs.com", "tenant": "a", "site": "S", "_cutoff": cutoff}))
    assert len(bodies) == 2  # third page never requested: page two already ends past the window
    assert bodies[0]["appliedFacets"] == {"locationCountry": [collector.WORKDAY_INDIA]}
    assert bodies[0]["searchText"] == "" and len(stubs) == 40


def test_workday_falls_back_when_country_facet_is_named_differently(monkeypatch):
    bodies = []

    def http(url, body=None, **kwargs):
        bodies.append(json.loads(json.dumps(body)))
        if "locationCountry" in body["appliedFacets"]:
            return 400, "{}"
        return 200, json.dumps(_workday_page(["Posted Today"], 1))

    monkeypatch.setattr(collector, "http", http)
    monkeypatch.setattr(collector, "PAUSE", 0)
    stubs = list(collector.workday({"host": "a.wd1.myworkdayjobs.com", "tenant": "a", "site": "S"}))
    assert [list(b["appliedFacets"]) for b in bodies] == [["locationCountry"], ["Location_Country"]]
    assert len(stubs) == 1


def test_workday_location_facet_selects_mumbai(monkeypatch):
    calls = []
    facets = {"facets": [{"facetParameter": "locationMainGroup", "values": [{"facetParameter": "locations", "values": [
        {"id": "m", "descriptor": "Mumbai, India"}, {"id": "c", "descriptor": "Chennai, India"},
        {"id": "g", "descriptor": "Gurgaon, Haryana, India"}]}]}], "total": 3, "jobPostings": []}

    def get_json(url, body=None, **kwargs):
        calls.append(body)
        return facets if not body["appliedFacets"] else _workday_page(["Posted Today"], 1)

    monkeypatch.setattr(collector, "get_json", get_json)
    monkeypatch.setattr(collector, "http", lambda url, body=None, **k: (200, json.dumps(get_json(url, body))))
    monkeypatch.setattr(collector, "PAUSE", 0)
    list(collector.workday({"host": "a.wd1.myworkdayjobs.com", "tenant": "a", "site": "S", "location_facet": "locations"}))
    assert calls[0]["limit"] == 1
    assert sorted(calls[-1]["appliedFacets"]["locations"]) == ["m"]


def test_blocked_detail_keeps_role_from_listing(monkeypatch, tmp_path):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": [{"name": "Acme", "type": "workday", "host": "acme.wd1.myworkdayjobs.com"}]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "PAUSE", 0)
    calls = []
    hint = collector.workday_posted_hint("Posted 2 Days Ago")

    def detail():
        calls.append(1)
        raise collector.Blocked("HTTP 429 (challenge)")

    def adapter(company):
        for i in range(2):
            yield {"title": "Data Analyst", "location": "Mumbai, India", "reqId": str(i), "postedDate": None,
                   "postedHint": hint, "applyLink": f"https://x/{i}", "detail": detail}

    monkeypatch.setattr(collector, "ADAPTERS", {"workday": adapter})
    out = tmp_path / "s.json"
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        status = collector.collect(7, status_path=str(out))
    roles = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert len(calls) == 1  # after the first challenge, no more detail requests
    assert len(roles) == 2 and all(r["detailPending"] and r["postedDate"] is None and r["postingDateUnknown"] and r["descriptionText"] == "" for r in roles)
    assert status["Acme"]["state"] == "partial"


def test_previous_misses_go_first():
    companies = [{"name": "A"}, {"name": "B"}, {"name": "C"}]
    previous = {"A": {"state": "ok"}, "B": {"state": "blocked"}, "C": {"state": "skipped"}}
    assert [c["name"] for c in collector.prioritise(companies, previous)] == ["B", "C", "A"]
    assert collector.prioritise(companies, None) == companies


def test_longer_collection_lanes_start_earlier_without_reordering_their_sources():
    quick_retry = [{"name": "A"}]
    shared_retry_lane = [{"name": "B"}, {"name": "C"}]
    settled = [{"name": "D"}]
    previous = {
        "A": {"state": "blocked", "seconds": 5},
        "B": {"state": "skipped", "seconds": 0},
        "C": {"state": "ok", "seconds": 30},
        "D": {"state": "ok", "seconds": 100},
    }
    lanes = [quick_retry, settled, shared_retry_lane]
    assert collector.order_collection_lanes(lanes, previous) == [shared_retry_lane, quick_retry, settled]
    assert collector.order_collection_lanes(lanes, None) == [shared_retry_lane, quick_retry, settled]


def test_jibe_reads_listing_with_descriptions_and_stops_at_window(monkeypatch):
    today = date.today()
    pages = {1: {"totalCount": 300, "jobs": [
        {"data": {"slug": "1", "req_id": "1", "title": "Data Analyst", "full_location": "Gurugram, India",
                  "posted_date": f"{today.isoformat()}T10:00:00+0000", "description": "<p>Build dashboards</p>",
                  "qualifications": "SQL"}},
        {"data": {"slug": "2", "req_id": "2", "title": "Analyst", "full_location": "Mumbai, India",
                  "posted_date": f"{(today - timedelta(days=40)).isoformat()}T10:00:00+0000"}}]}}
    urls = []

    def get_json(url, *args, **kwargs):
        urls.append(url)
        return pages[int(url.split("page=")[1].split("&")[0])]

    monkeypatch.setattr(collector, "get_json", get_json)
    cutoff = (today - timedelta(days=7)).isoformat()
    stubs = list(collector.jibe({"host": "careers.example.com", "_cutoff": cutoff}))
    assert len(urls) == 1 and "location=India" in urls[0] and "sortBy=posted_date" in urls[0]
    assert stubs[0]["applyLink"] == "https://careers.example.com/jobs/1"
    det = stubs[0]["detail"]()
    assert det["postedDate"] == today.isoformat() and "Build dashboards" in det["descriptionText"] and "SQL" in det["descriptionText"]


def test_transient_detail_preserves_dated_listing(monkeypatch):
    monkeypatch.setattr(collector, "PAUSE", 0)
    def detail():
        raise TimeoutError("detail timed out")
    def adapter(company):
        yield {"title": "Pricing Analyst", "location": "Mumbai, India", "reqId": "priced",
               "postedDate": "2026-11-26", "applyLink": "https://example.com/job/priced", "detail": detail}
    monkeypatch.setitem(collector.ADAPTERS, "lever", adapter)
    status = {"listed": 0, "in_cities": 0, "kept": 0}
    roles = []
    collector.collect_company({"name": "Acme", "type": "lever"}, "2026-11-20", status, roles)
    assert status["detail_errors"] == 1
    assert len(roles) == 1 and roles[0]["detailPending"]


def test_smartrecruiters_empty_page_before_total_is_incomplete(monkeypatch):
    monkeypatch.setattr(collector, "get_json", lambda url: {"content": [], "totalFound": 1})
    with pytest.raises(RuntimeError, match="pagination ended"):
        list(collector.smartrecruiters({"slug": "acme"}))


def test_phonepe_uses_public_rows_and_official_posting_date(monkeypatch):
    snapshot = {
        "totalCount": 2,
        "results": [
            {"status": "PRIVATE", "applyUrl": None},
            {"status": "PUBLIC", "title": "Business Analyst", "location": "Bengaluru",
             "applyUrl": "https://jobs.smartrecruiters.com/PHONEPELIMITED/10001-business-analyst",
             "updatedAt": "/Date(1794441600000)/"},
        ],
    }
    page = '<meta itemprop="datePosted" content="2026-11-25T10:00:00Z">'
    page += '<section class="job-section" id="st-jobDescription"><p>Analyze pricing.</p></section>'
    monkeypatch.setattr(collector, "http", lambda url, **kw: (
        200, json.dumps(snapshot) if url.endswith(".json") else page
    ))
    [job] = collector.phonepe({"feed_url": "https://www.phonepe.com/jobs.json"})
    assert job["reqId"] == "10001"
    assert job["postedDate"] is None
    assert job["detail"]() == {"postedDate": "2026-11-25", "descriptionText": "Analyze pricing."}


def test_company_deadline_stops_retry_wait(monkeypatch):
    token = collector._company_deadline.set(collector.time.monotonic() + 1)
    try:
        def fail_sleep(seconds):
            pytest.fail("sleep would exceed the company deadline")
        monkeypatch.setattr(collector.time, "sleep", fail_sleep)
        with pytest.raises(collector.CollectionDeadline):
            collector.pause(2)
    finally:
        collector._company_deadline.reset(token)


def test_workday_repeated_page_is_incomplete(monkeypatch):
    payload = json.dumps(_workday_page(["Posted Today"] * 20, 50))
    monkeypatch.setattr(collector, "http", lambda *a, **kw: (200, payload))
    monkeypatch.setattr(collector, "PAUSE", 0)
    with pytest.raises(RuntimeError, match="pagination stalled"):
        list(collector.workday({"host": "a.wd1.myworkdayjobs.com", "tenant": "a", "site": "S"}))


def test_portal_policy_checks_rules_for_each_path(monkeypatch):
    from urllib.request import Request
    from urllib.robotparser import RobotFileParser
    rules = RobotFileParser()
    rules.parse(["User-agent: *", "Disallow: /private", "Crawl-delay: 2"])
    calls = []
    monkeypatch.setattr(collector, "read_robots", lambda origin, **kwargs: calls.append(origin) or rules)
    policy = collector.RobotsPolicy()
    public_request = Request("https://careers.example.com/public")
    assert policy.https_request(public_request) is public_request
    with pytest.raises(collector.PortalRestricted, match="robots.txt excludes"):
        policy.https_request(Request("https://careers.example.com/private"))
    assert calls == ["https://careers.example.com"]


def test_unknown_date_is_preserved_when_detail_is_temporarily_unavailable(monkeypatch):
    monkeypatch.setattr(collector, "PAUSE", 0)
    def detail():
        raise TimeoutError("detail timed out")
    def adapter(company):
        yield {"title": "Data Analyst", "location": "Mumbai, India", "reqId": "1",
               "postedDate": None, "applyLink": "https://example.com/jobs/1", "detail": detail}
    monkeypatch.setitem(collector.ADAPTERS, "workday", adapter)
    status = {"listed": 0, "in_cities": 0, "kept": 0}
    roles = []
    collector.collect_company({"name": "Acme", "type": "workday"}, "2026-11-20", status, roles)
    assert roles[0]["postedDate"] is None
    assert roles[0]["detailPending"]
    assert collector.source_state({**status, "type": "workday"}) == "partial"


def test_jsonld_remote_eligibility_requires_india(monkeypatch):
    posting = {"@type": "JobPosting", "title": "Growth Analyst", "jobLocationType": "TELECOMMUTE",
               "applicantLocationRequirements": [{"@type": "Country", "name": "US"}]}

    def http(*args, **kwargs):
        return 200, f'<script type="application/ld+json">{json.dumps(posting)}</script>'

    monkeypatch.setattr(collector, "http", http)
    url = "https://careers.example.com/job/123"
    assert not collector.location_ok(collector.jsonld_detail(url)["location"])
    posting["applicantLocationRequirements"].append({"@type": "Country", "name": "India"})
    assert collector.jsonld_detail(url)["location"] == "Remote India"


def test_bnp_paribas_follows_linked_pages_and_rejects_repeated_results(monkeypatch):
    start = "https://group.bnpparibas/en/careers/all-job-offers/india"
    next_page = start + "?page=2"
    def card(slug, title):
        return (f'<article class="card-custom card-offer category-2">'
                f'<a href="/en/careers/job-offer/{slug}" class="card-link">'
                f'<h3>{title}</h3><div class="offer-location">Mumbai, India</div></a></article>')
    pages = {
        start: card("first", "Decision Science Specialist") +
        '<a href="?page=2" aria-label="Go to the next page">Next</a>',
        next_page: card("second", "Pricing Analyst"),
    }
    monkeypatch.setattr(collector, "http", lambda url, **kwargs: (200, pages[url]))
    monkeypatch.setattr(collector, "PAUSE", 0)
    config = {"career_url": start}
    assert [job["reqId"] for job in collector.bnp_paribas(config)] == ["first", "second"]
    pages[next_page] = card("first", "Decision Science Specialist")
    with pytest.raises(ValueError, match="no new listings"):
        list(collector.bnp_paribas(config))


def test_description_first_keeps_role_without_title_keyword(monkeypatch):
    monkeypatch.setattr(collector, "PAUSE", 0)
    def adapter(_):
        yield {"title": "Commercial Associate", "location": "Mumbai, India", "reqId": "123",
               "postedDate": "2026-11-27", "applyLink": "https://example.com/jobs/123",
               "detail": lambda: {"descriptionText": "Build SQL dashboards and pricing models."}}
    monkeypatch.setitem(collector.ADAPTERS, "test", adapter)
    roles = []
    collector.collect_company({"name": "Acme", "type": "test"},
                              "2026-11-20", {"listed": 0, "in_cities": 0, "kept": 0}, roles)
    assert roles[0]["descriptionText"] == "Build SQL dashboards and pricing models."


def test_bnp_application_link_must_point_to_employer_ats(monkeypatch):
    detail = '<script type="application/ld+json">{"@type":"JobPosting","title":"Analyst","description":"Model data","identifier":{"value":"REQ1"}}</script>'
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (
        200, detail + '<a href="https://bwelcome.hr.bnpparibas/en_US/externalcareers/JobDetails?jobId=42&amp;source=official">Apply</a>'))
    job = collector.jsonld_detail("https://group.bnpparibas/example", bnp_application=True)
    assert job["officialReqId"] == "REQ1"
    assert job["officialApplicationUrl"].endswith("jobId=42&source=official")
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (
        200, detail + '<a href="https://example.com/en_US/externalcareers/JobDetails?jobId=42">Apply</a>'))
    with pytest.raises(ValueError, match="no official application"):
        collector.jsonld_detail("https://group.bnpparibas/example", bnp_application=True)


def test_natwest_india_cards_keep_location_and_original_detail_url(monkeypatch):
    start = "https://jobs.natwestgroup.com/search/jobs/in/country/india"
    page = ('<a class="job" href="/jobs/123-example" data-job-card="true">'
            '<p class="job__title">Commercial Associate</p>'
            '<p class="job__location">Mumbai, India</p><p class="job__reference">R-123</p></a>')
    monkeypatch.setattr(collector, "http", lambda url, **kwargs: (200, page))
    [job] = collector.natwest({"career_url": start})
    assert job["applyLink"] == "https://jobs.natwestgroup.com/jobs/123-example"
    assert job["reqId"] == "R-123"
    assert job["title"] == "Commercial Associate"
    assert job["location"] == "Mumbai, India"


def test_bnp_advertised_count_detects_missing_next_link(monkeypatch):
    page = ('<article class="card-offer"><a href="/en/careers/job-offer/one" class="card-link">'
            '<h3>Commercial Associate</h3><div class="offer-location">Mumbai, India</div></a></article>'
            '<button>See more job offers (10 left)</button>')
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    with pytest.raises(ValueError, match="1 of 11"):
        list(collector.bnp_paribas({"career_url": "https://group.bnpparibas/en/careers/all-job-offers/india"}))


def test_undated_official_job_is_retained_without_inventing_freshness(monkeypatch):
    def adapter(_):
        yield {"title": "Commercial Associate", "location": "Mumbai, India", "reqId": "undated",
               "postedDate": None, "applyLink": "https://example.com/jobs/undated",
               "detail": lambda: {"descriptionText": "Build SQL dashboards and pricing models.", "open": True}}
    monkeypatch.setitem(collector.ADAPTERS, "test", adapter)
    roles = []
    collector.collect_company({"name": "Acme", "type": "test"}, "2026-11-20",
                              {"listed": 0, "in_cities": 0, "kept": 0}, roles)
    assert len(roles) == 1
    assert roles[0]["postedDate"] is None
    assert roles[0]["postingDateUnknown"] is True
    assert "detailPending" not in roles[0]


@pytest.mark.parametrize('payload', [{}, {'data': {'jobs': []}},
    {'totalHits': 3, 'data': {'jobs': []}}])
def test_phenom_missing_or_incomplete_results_are_not_successful_zero(monkeypatch, payload):
    monkeypatch.setattr(collector, 'get_json', lambda *a, **kw: {'refineSearch': payload})
    with pytest.raises(ValueError):
        list(collector.phenom({'host': 'example.com', 'page_id': 'p'}))


def test_phenom_explicit_zero_and_duplicate_page(monkeypatch):
    monkeypatch.setattr(collector, 'get_json', lambda *a, **kw:
                        {'refineSearch': {'totalHits': 0, 'data': {'jobs': []}}})
    assert list(collector.phenom({'host': 'example.com', 'page_id': 'p'})) == []
    monkeypatch.setattr(collector, 'get_json', lambda *a, **kw:
                        {'refineSearch': {'totalHits': 3, 'data': {'jobs': [{'jobId': '1'}]}}})
    with pytest.raises(ValueError, match='stalled|repeated'):
        list(collector.phenom({'host': 'example.com', 'page_id': 'p'}))


def test_workday_zero_total_on_later_pages_does_not_truncate(monkeypatch):
    offsets = []
    def http(url, body=None, **kwargs):
        offset = body['offset']
        offsets.append(offset)
        jobs = [{'title': 'Commercial Associate', 'externalPath': f'/job/{i}',
                 'locationsText': 'Mumbai', 'bulletFields': [str(i)]}
                for i in range(offset, min(offset + 20, 43))]
        return 200, json.dumps({'total': 43 if offset == 0 else 0, 'jobPostings': jobs})
    monkeypatch.setattr(collector, 'http', http)
    rows = list(collector.workday({'host': 'example.com', 'tenant': 'acme', 'site': 'jobs'}))
    assert len(rows) == 43
    assert offsets == [0, 20, 40]


def test_phenom_traverses_more_than_one_thousand_rows(monkeypatch):
    offsets = []
    def get_json(url, body=None, **kwargs):
        offset = body['from']; offsets.append(offset)
        return {'refineSearch': {'totalHits': 1001, 'data': {'jobs': [
            {'jobId': str(i), 'title': 'Commercial Associate', 'location': 'Mumbai'}
            for i in range(offset, min(offset + 50, 1001))]}}}
    monkeypatch.setattr(collector, 'get_json', get_json)
    rows = list(collector.phenom({'host': 'example.com', 'page_id': 'p'}))
    assert len(rows) == 1001
    assert offsets[-1] == 1000


def test_phenom_total_counts_location_copies_but_emits_unique_requisitions(monkeypatch):
    jobs = [{'jobId': '1', 'location': 'Mumbai'}, {'jobId': '1', 'location': 'Pune'},
            {'jobId': '2', 'location': 'Mumbai'}]
    monkeypatch.setattr(collector, 'get_json', lambda *a, **kw:
                        {'refineSearch': {'totalHits': 3, 'data': {'jobs': jobs}}})
    rows = list(collector.phenom({'host': 'example.com', 'page_id': 'p'}))
    assert [r['reqId'] for r in rows] == ['1', '2']


def test_workday_short_page_preserves_observed_jobs_and_reports_partial(tmp_path, monkeypatch, capsys):
    company = {"name": "Acme", "type": "workday", "host": "acme.wd1.myworkdayjobs.com",
               "tenant": "acme", "site": "careers"}
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"companies": [company]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "PAUSE", 0)
    offsets = []

    def http(_url, body):
        offset = body["offset"]
        offsets.append(offset)
        jobs = [
            {"title": "Data Analyst", "externalPath": f"/job/{i}",
             "locationsText": "Mumbai", "bulletFields": [str(i)], "postedOn": "Posted Today"}
            for i in range(offset, 20 if offset == 0 else 22)
        ]
        if offset:
            jobs[-1]["postedOn"] = "Posted 30 Days Ago"
        return 200, json.dumps({"total": 50 if offset == 0 else 0, "jobPostings": jobs})

    monkeypatch.setattr(collector, "http", http)
    monkeypatch.setattr(collector, "workday_detail", lambda *_: {
        "postedDate": collector.today(), "descriptionText": "Build dashboards.", "open": True,
    })
    status = collector.collect(7)["Acme"]
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert offsets == [0, 20]
    assert status["state"] == "partial"
    assert "short page at offset 20" in status["error"]
    assert status["listed"] == 22
    assert {r["reqId"] for r in rows} == {str(i) for i in range(21)}


def test_listed_role_reuses_a_recent_detail_from_the_feed(monkeypatch):
    fetched = []

    def adapter(_):
        for req in ("KNOWN", "NEW"):
            yield {"title": "Data Analyst", "location": "Mumbai, India", "reqId": req, "postedDate": None,
                   "applyLink": f"https://example.com/jobs/{req}",
                   "detail": lambda req=req: fetched.append(req) or {
                       "descriptionText": "Fresh JD", "postedDate": "2026-11-27"}}

    monkeypatch.setitem(collector.ADAPTERS, "test", adapter)
    monkeypatch.setattr(collector, "KNOWN_DETAILS", {"acme|known": {
        "descriptionText": "Stored JD", "postedDate": "2026-11-26", "detailCheckedAt": "2026-11-29T01:00:00+00:00"}})
    status, roles = {"listed": 0, "in_cities": 0, "kept": 0}, []
    collector.collect_company({"name": "Acme", "type": "test"}, "2026-11-20", status, roles)
    assert fetched == ["NEW"]
    assert status["detail_cached"] == 1 and status["kept"] == 2
    known, new = roles
    assert known["descriptionText"] == "Stored JD" and known["postedDate"] == "2026-11-26"
    assert known["detailCheckedAt"] == "2026-11-29T01:00:00+00:00"
    assert new["descriptionText"] == "Fresh JD" and new["detailCheckedAt"]


def peoplestrong_pages(host, dates_by_page, total):
    urls = []

    def get_json(url, body=None):
        urls.append(url)
        offset = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["offset"][0])
        page = offset // 2
        rows = [{"jobCode": f"J/{page}/{i}", "jobTitle": "Analyst", "jobDetailUrl": f"https://{host}/job/detail/J_{page}_{i}",
                 "jobPostedDate": posted, "locationHierarchyComplete": "India>Maharashtra>Mumbai"}
                for i, posted in enumerate(dates_by_page[page])]
        return {"totalRecords": total, "response": rows}

    return urls, get_json


def test_peoplestrong_stops_paging_once_newest_first_listing_passes_the_window(monkeypatch):
    host = "careers.peoplestrong.test"
    dates = [["2026-11-28", "2026-11-25"], ["2026-11-21", "2026-11-10"], ["2026-11-01", "2026-10-30"]]
    urls, get_json = peoplestrong_pages(host, dates, total=6)
    monkeypatch.setattr(collector, "get_json", get_json)
    jobs = list(collector.peoplestrong({"host": host, "_cutoff": "2026-11-20"}))
    assert len(urls) == 2 and len(jobs) == 4


def test_peoplestrong_reads_every_page_when_listing_is_not_date_ordered(monkeypatch):
    host = "careers.peoplestrong.test"
    dates = [["2026-11-28", "2026-11-25"], ["2026-11-10", "2026-11-27"], ["2026-11-01", "2026-10-30"]]
    urls, get_json = peoplestrong_pages(host, dates, total=6)
    monkeypatch.setattr(collector, "get_json", get_json)
    jobs = list(collector.peoplestrong({"host": host, "_cutoff": "2026-11-20"}))
    assert len(urls) == 3 and len(jobs) == 6


@pytest.mark.parametrize("retry_stalls", [False, True])
def test_peoplestrong_restarts_inconsistent_inventory_once(monkeypatch, retry_stalls):
    host = "careers.peoplestrong.test"
    # The first scan starts at three openings and sees four on the second page.
    # The second scan begins with a different result set.
    pages = iter([(3, ["old", "retained"]), (4, ["shifted"]), (2, ["retained"]), (2, [] if retry_stalls else ["last"])])
    offsets = []

    def get_json(url, body=None):
        if "/jobs/" in url:
            offsets.append(int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["offset"][0]))
        posted = "2026-11-28" if len(offsets) >= 3 else "2026-11-27"
        if "/jobs/" not in url:
            code = urllib.parse.urlsplit(url).path.split("/")[-2]
            return {"response": {"requisitionCode": code, "requisitionStatus": "OPEN",
                                 "CandidatePortalStartDate": posted, "jobDescription": "Analyst details"}}
        count, codes = next(pages)
        return {"totalRecords": count, "response": [
            {"jobCode": code, "jobTitle": "Analyst", "jobDetailUrl": f"https://{host}/job/detail/{code}",
             "jobPostedDate": posted, "locationHierarchyComplete": "India>Maharashtra>Mumbai"}
            for code in codes]}

    monkeypatch.setattr(collector, "get_json", get_json)
    monkeypatch.setattr(collector, "KNOWN_DETAILS", {})
    company = {"name": "Example", "type": "peoplestrong", "host": host}
    status = {"type": "peoplestrong", "listed": 0, "kept": 0, "in_cities": 0, "error": None}
    roles = [{"reqId": "prior"}]
    if retry_stalls:
        with pytest.raises(collector.PeopleStrongPaginationChanged, match="0 rows at offset 1 of 2"):
            collector.collect_with_fallback(company, "2026-11-20", status, roles)
        assert [r["reqId"] for r in roles] == ["prior", "old", "retained"]
        assert roles[-1]["postedDate"] == "2026-11-27"
        assert status["listed"] == status["kept"] == 2
        assert not status.get("listing_complete")
    else:
        collector.collect_with_fallback(company, "2026-11-20", status, roles)
        assert [r["reqId"] for r in roles] == ["prior", "retained", "last"]
        assert roles[1]["postedDate"] == "2026-11-28"
        assert status["listed"] == status["kept"] == 2
        assert status["listing_complete"]
    assert "total changed from 3 to 4 at offset 2" in status["pagination_retry"]
    assert offsets == [0, 2, 0, 1]


def _robots_error(code, headers=None):
    return HTTPError("https://t.wd1.myworkdayjobs.com/robots.txt", code, "error", headers or {}, io.BytesIO(b""))


@pytest.fixture
def robots_cache(monkeypatch):
    cache = {}
    monkeypatch.setattr(collector, "ROBOTS_CACHE", cache)
    return cache


def test_robots_rate_limit_is_paced_retried_and_cached(monkeypatch, robots_cache):
    from urllib.request import Request
    calls, throttled = [], []
    monkeypatch.setattr(collector, "throttle", throttled.append)

    def read(origin, timeout=15, on_policy=None, **_):
        calls.append(origin)
        if len(calls) == 1:
            raise _robots_error(429)
        on_policy("User-agent: *\nDisallow: /private\n")
        return collector.parse_robots("User-agent: *\nDisallow: /private\n")

    monkeypatch.setattr(collector, "read_robots", read)
    origin = "https://t.wd1.myworkdayjobs.com"
    policy = collector.RobotsPolicy()
    policy.https_request(Request(origin + "/wday/cxs/t/S/jobs"))
    assert calls == [origin, origin]
    # Each robots.txt attempt and the guarded request are paced in the host's rate group.
    assert throttled == ["t.wd1.myworkdayjobs.com"] * 3
    assert robots_cache[origin]["body"].startswith("User-agent")
    # The next run reuses the fresh copy without asking the portal again.
    monkeypatch.setattr(collector, "read_robots", lambda *a, **k: pytest.fail("fresh policy re-fetched"))
    with pytest.raises(collector.RobotsPathExcluded):
        collector.RobotsPolicy().https_request(Request(origin + "/private"))


def test_stale_robots_policy_is_used_only_when_the_live_file_is_unreachable(monkeypatch, robots_cache):
    import datetime as dt
    from urllib.request import Request
    monkeypatch.setattr(collector, "throttle", lambda host: None)
    origin = "https://t.wd1.myworkdayjobs.com"
    fetched = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)).isoformat()
    robots_cache[origin] = {"body": "User-agent: *\nAllow: /\n", "fetched_at": fetched}

    def unreachable(*a, **k):
        raise _robots_error(503)

    monkeypatch.setattr(collector, "read_robots", unreachable)
    request = Request(origin + "/wday/cxs/t/S/jobs")
    assert collector.RobotsPolicy().https_request(request) is request

    def refused(*a, **k):
        raise _robots_error(403)

    monkeypatch.setattr(collector, "read_robots", refused)
    with pytest.raises(collector.PortalRestricted, match="robots.txt unavailable"):
        collector.RobotsPolicy().https_request(request)

    robots_cache[origin]["fetched_at"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)).isoformat()
    monkeypatch.setattr(collector, "read_robots", unreachable)
    with pytest.raises(collector.PortalRestricted, match="503"):
        collector.RobotsPolicy().https_request(request)


def test_robots_challenge_retries_share_the_rate_group_budget(monkeypatch, robots_cache):
    from urllib.request import Request
    monkeypatch.setattr(collector, "throttle", lambda host: None)
    monkeypatch.setattr(collector, "CHALLENGE_BUDGET", 0.0)
    monkeypatch.setattr(collector, "CHALLENGE_BACKOFF", (20.0, 60.0))
    calls = []
    monkeypatch.setattr(collector, "read_robots",
                        lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(_robots_error(429)))
    with pytest.raises(collector.PortalRestricted, match="429"):
        collector.RobotsPolicy().https_request(Request("https://t.wd1.myworkdayjobs.com/x"))
    assert calls == [1]  # the spent budget means no wait and no retry


def test_robots_cache_round_trip_drops_expired_and_foreign_entries(tmp_path, robots_cache):
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc)
    path = tmp_path / "robots.json"
    path.write_text(json.dumps({
        "https://a.example": {"body": "User-agent: *", "fetched_at": now.isoformat()},
        "https://old.example": {"body": "", "fetched_at": (now - dt.timedelta(days=30)).isoformat()},
        "http://plain.example": {"body": "", "fetched_at": now.isoformat()},
        "https://bad.example": {"body": 3, "fetched_at": now.isoformat()},
    }))
    collector.load_robots_cache(path)
    assert list(robots_cache) == ["https://a.example"]
    collector.save_robots_cache(path)
    assert list(json.loads(path.read_text())) == ["https://a.example"]


def test_companies_outside_mumbai_are_not_collected():
    with open(collector.CONFIG, encoding="utf-8") as f:
        companies = json.load(f)["companies"]
    outside = [c for c in companies if c.get("outside_mumbai")]
    assert outside, "the registry records which employers are outside the Mumbai scope"
    for c in outside:
        assert c.get("enabled") is False and "enabled to true" in c.get("reason", ""), c["name"]


def test_detail_cache_does_not_cross_sources_or_changed_links(monkeypatch):
    link = "https://example.test/jobs/1"
    record = {"source": "oracle", "applyLink": link, "descriptionText": "Official description"}
    monkeypatch.setattr(collector, "KNOWN_DETAILS", {"acme|1": record})

    assert collector.known_detail("Acme", 1, "oracle", link)["descriptionText"] == record["descriptionText"]
    assert collector.known_detail("Acme", 1, "lever", link) is None
    assert collector.known_detail("Acme", 1, "oracle", link + "/new") is None


def test_old_listed_detail_is_cached_across_runs(tmp_path, monkeypatch):
    source = {"name": "Acme", "type": "fixture"}
    calls = []
    link = "https://example.test/jobs/1"

    def adapter(company):
        def detail():
            calls.append(1)
            return {"open": True, "postedDate": "2020-01-01", "descriptionText": "Official description"}

        yield {"reqId": "1", "location": "Mumbai", "postedDate": None, "applyLink": link, "detail": detail}

    monkeypatch.setattr(collector, "ADAPTERS", {"fixture": adapter})
    monkeypatch.setattr(collector, "KNOWN_DETAILS", {})
    status = dict(listed=0, in_cities=0, kept=0)
    collector.collect_company(source, "2026-11-24", status, [])
    assert status["kept"] == 0
    path = tmp_path / "details.json"
    collector.save_detail_cache(path)
    monkeypatch.setattr(collector, "KNOWN_DETAILS", collector.load_detail_cache(path))

    status = dict(listed=0, in_cities=0, kept=0)
    collector.collect_company(source, "2026-11-24", status, [])
    assert status["detail_cached"] == 1 and status["kept"] == 0
    assert calls == [1]


@pytest.mark.parametrize("only", [None, "Axis Max Life"])
def test_retired_source_cannot_be_collected(monkeypatch, only):
    monkeypatch.setattr(collector, "ADAPTERS", {"zwayam": lambda c: (
        pytest.fail("Axis Max Life should not be queried") if c["name"] == "Axis Max Life" else iter(())
    )})
    status = collector.collect(7, only=only)
    assert "Axis Max Life" not in status


def test_bofa_detail_accepts_literal_newlines_in_jobposting(monkeypatch):
    monkeypatch.setattr(collector, "get_json", lambda *a, **kw: {"jobsList": [
        {"jcrURL": "/job-detail/123", "jobRequisitionId": "123", "postingTitle": "Analyst"}
    ]})
    page = """<script type="application/ld+json">
    {"@type":"JobPosting","title":"Analyst","datePosted":"12/01/2026","description":"First line
    Second line"}</script>"""
    monkeypatch.setattr(collector, "http", lambda *a, **kw: (200, page))

    job = next(collector.bofa({"host": "careers.bankofamerica.com"}))
    assert job["detail"]()["descriptionText"] == "First line\n Second line"


def test_siemens_detail_requires_matching_job_id(monkeypatch):
    page = """
    <meta property="og:title" content="Analyst">
    <div class="article__content__view__field__label">Job ID</div>
    <div class="article__content__view__field__value">123</div>
    <div class="article__content__view__field__label">Posted since</div>
    <div class="article__content__view__field__value">20-Nov-2026</div>
    <article><div id="section1__content">
    <div class="article__content__view__field__value"><p>Analyze sales.</p></div>
    </div></article>
    """
    monkeypatch.setattr(collector, "http", lambda *a, **kw: (200, page))
    url = "https://jobs.siemens.com/en_US/externaljobs/JobDetail/"
    result = collector.jsonld_detail(url + "123", fallback=collector.siemens_posting)
    assert result["postedDate"] == "2026-11-20"
    assert result["descriptionText"] == "Analyze sales."
    with pytest.raises(ValueError, match="no recognized posting data"):
        collector.jsonld_detail(url + "456", fallback=collector.siemens_posting)


@pytest.mark.parametrize("empty", [False, True])
def test_teamtailor_reads_filtered_board(monkeypatch, empty):
    url = "https://employer.teamtailor.com/jobs?location=Mumbai"
    detail = "https://employer.teamtailor.com/jobs/123-analyst"
    card = """<li class="w-full"><a href="/jobs/123-analyst">
        <span></span> Analyst</a><div class="text-md mt-4"><span>Mumbai</span></div></li>"""
    page = '<turbo-frame id="jobs_list">' + ("No matching jobs" if empty else card) + "</turbo-frame>"
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    monkeypatch.setattr(collector, "jsonld_detail", lambda url: {"url": url, "postedDate": "2026-12-03"})

    jobs = list(collector.teamtailor({"career_url": url}))
    if empty:
        assert jobs == []
    else:
        job, = jobs
        assert (job["reqId"], job["title"], job["location"], job["applyLink"]) == ("123", "Analyst", "Mumbai", detail)
        assert job["detail"]() == {"url": detail, "postedDate": "2026-12-03"}


@pytest.mark.parametrize("total", [0, 1, 2])
def test_beiersdorf_reconciles_mumbai_inventory(monkeypatch, total):
    url = "https://www.beiersdorf.com/career/your-application/job-search?city=Mumbai"
    detail = "https://www.beiersdorf.com/career/jobs/" + "a" * 32
    card = f"""<li class="cw-job slider-arrow-right"><a href="{detail}">
        <div class="cw-job-title">Analyst</div><span>Mumbai, India</span></a></li>"""
    page = f'<div id="result" data-result-count="{total}">' + (card if total else "") + "</div>"
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    monkeypatch.setattr(collector, "jsonld_detail", lambda url, *, strict: (url, strict))

    jobs = collector.beiersdorf({"career_url": url})
    if not total:
        assert list(jobs) == []
        return
    job = next(jobs)
    assert job["location"] == "Mumbai, India"
    assert job["detail"]() == (detail, False)
    if total == 1:
        assert list(jobs) == []
    else:
        with pytest.raises(ValueError, match="1 of 2 advertised jobs"):
            next(jobs)


def novo_row(req_id="349465.en_GB", title="Product Specialist", location="India, Mumbai"):
    return {"jobId": req_id, "jobTitle": title, "jobLocationLabel": location,
            "jobCountry": {"value": "India"}}


def novo_inventory(jobs, count=None):
    return json.dumps({"status": 200, "data": {"countriesParam": ["India"], "jobs": jobs,
                                             "totalMatches": len(jobs) if count is None else count}})


@pytest.mark.parametrize(("jobs", "count", "message"), [
    ([novo_row()], 2, "advertised count"),
    ([novo_row(), novo_row(title="Different role")], 2, "Conflicting"),
])
def test_novo_nordisk_rejects_inconsistent_inventory(monkeypatch, jobs, count, message):
    monkeypatch.setattr(collector, "http", lambda *_, **__: (200, novo_inventory(jobs, count)))
    with pytest.raises(ValueError, match=message):
        list(collector.novo_nordisk({"host": "www.novonordisk.co.in"}))


@pytest.mark.parametrize(("posting_date", "valid_through"), [
    (None, None),
    ("2026-12-01", None),
    ("2026-12-01", "2026-12-02"),
])
def test_novo_nordisk_collects_unique_mumbai_requisitions(monkeypatch, posting_date, valid_through):
    monkeypatch.setattr(collector, "KNOWN_DETAILS", {})
    monkeypatch.setattr(collector, "today", lambda: "2026-12-04")
    jobs = [novo_row(), novo_row(), novo_row("349466.en_GB", location="India, Bangalore")]
    schema = json.dumps({"@type": "JobPosting", "title": "Product Specialist",
                         "datePosted": posting_date, "validThrough": valid_through})
    detail = f'''
    <p><b>Location</b></p><p>Mumbai, India</p>
    <a href="https://career2.successfactors.eu/career?career_ns=job_listing&amp;company=novonordisk&amp;career_job_req_id=349465">
      <button aria-label="Apply now">Apply now</button>
    </a>
    <div class="job-display-details right-column"><p>Official job description.</p>
    <div class="job-display-details-buttons">
    <script type="application/ld+json">{schema}</script>
    '''

    def fake_http(url, **kwargs):
        if "/careersearch?" in url:
            assert url.endswith("keyword=&country=India&category=&locale=en")
            return 200, novo_inventory(jobs)
        assert url == "https://www.novonordisk.co.in/careers/find-a-job/job-ad.349465.en_GB.html"
        return 200, detail

    monkeypatch.setattr(collector, "http", fake_http)
    st, roles = {"listed": 0, "in_cities": 0, "kept": 0}, []
    collector.collect_company({"type": "novo_nordisk", "name": "Novo Nordisk", "host": "www.novonordisk.co.in"},
                              "2026-11-24", st, roles)
    assert st["listed"] == 2 and st["in_cities"] == 1 and st["listing_complete"]
    if valid_through:
        assert not roles
        assert [record["reqId"] for record in st["closures"]] == ["349465"]
        return
    assert len(roles) == 1
    assert roles[0]["officialReqId"] == "349465"
    assert roles[0]["postedDate"] == posting_date
    assert roles[0].get("postingDateUnknown", False) is (posting_date is None)
def test_paginated_structured_board_checks_page_and_requisition(monkeypatch):
    def http(url, **kwargs):
        number = 2 if "/page/2?" in url else 1
        rid = f"R{number}"
        job = {
            "requisitionID": rid, "title": "Analyst", "locations": [{"locationText": "Mumbai"}],
            "originalURL": f"analyst/job/{number:032x}",
            "applyURL": f"https://example.wd1.myworkdayjobs.com/Search/job/Mumbai/Analyst_{rid}-1",
        }
        return 200, "window.__PRELOAD_STATE__ = " + json.dumps({"jobSearch": {
            "params": {"page_number": number, "filter": {"country": ["India"]}},
            "totalJob": 2, "jobs": [job],
        }})

    monkeypatch.setattr(collector, "http", http)
    config = {"career_url": "https://example.test/jobs?filter%5Bcountry%5D%5B0%5D=India",
              "workday_host": "example.wd1.myworkdayjobs.com"}
    assert [job["reqId"] for job in collector.paginated_structured_board(config)] == ["R1", "R2"]


def test_eightfold_verified_inventory_rejects_truncated_page(monkeypatch):
    monkeypatch.setattr(collector, "get_json", lambda *a, **k: {"data": {"count": 2, "positions": [
        {"id": 1, "name": "Analyst", "locations": ["Mumbai"]},
    ]}})
    with pytest.raises(ValueError, match="count mismatch"):
        list(collector.eightfold({
            "host": "example.test", "domain": "example.test", "verify_inventory": True, "search_terms": [""],
        }))


def test_official_closure_notices_are_distinct_from_scripts_and_uncertain_responses(monkeypatch):
    link = "https://jobs.example.test/opening/123"
    page = '<main><button disabled>Sorry, this job has expired</button><a href="/search">Search jobs</a></main>'
    monkeypatch.setattr(collector, "http", lambda *_args, **_kwargs: (200, page))
    assert collector.check_one(link) == (False, "official page says posting closed")
    assert collector.closed_posting_message("<h2>This position has already been filled.</h2>")
    assert collector.closed_posting_message("<p>This job no longer exists.</p>")
    assert not collector.closed_posting_message(
        '<script>const error = "<h2>This position has been filled</h2>";</script>'
        "<p>Recruiters track when a position has been filled and record the outcome.</p>"
    )
    monkeypatch.setattr(collector, "http", lambda *_args, **_kwargs: (403, "Access blocked"))
    assert collector.check_one(link)[0] is None


def test_full_audit_distinguishes_closures_recovery_and_blocked_access(monkeypatch):
    jobs = [{"id": str(i), "company": "Acme", "applyLink": f"https://jobs.example.test/{i}",
             "status": "open", "detailPending": True} for i in range(3)]

    def detail(job, company):
        if job["id"] == "0":
            return {"open": True, "location": "Mumbai", "descriptionText": "Two years of analysis experience."}
        if job["id"] == "1":
            return collector.closed_detail("official detail HTTP 410")
        raise collector.Blocked("temporarily blocked")

    monkeypatch.setattr(collector, "published_job_detail", detail)
    first, second, third = collector.audit_published_jobs(jobs, [], [{"name": "Acme"}])
    assert first["verifiedLocation"] and first["detail"]["descriptionText"].startswith("Two years")
    assert second["reason"] == "official detail HTTP 410"
    assert "reason" not in third and "detail" not in third
    assert third["detailAuditAt"]


def test_zwayam_detail_recovers_description_when_original_date_is_unavailable(monkeypatch):
    response = {"id": 123, "status": 1, "jobConfigurationData": {"Description": "<p>3 years of experience</p>"}}
    monkeypatch.setattr(collector, "pause", lambda *_: None)
    monkeypatch.setattr(collector, "get_json", lambda *_args, **_kwargs: response)
    config = {"api_host": "careers.example.test", "company_id": "1"}
    detail = collector.zwayam_detail(config, 123, "analyst", None, require_date=False)
    assert detail == {"descriptionText": "3 years of experience", "postedDate": None, "open": True}
    with pytest.raises(ValueError, match="Posted On"):
        collector.zwayam_detail(config, 123, "analyst", None)
    with pytest.raises(ValueError, match="does not match"):
        collector.zwayam_detail(config, 456, "analyst", None, require_date=False)


def test_ashby_keeps_secondary_mumbai_location_and_ignores_unlisted_rows(monkeypatch):
    url = "https://jobs.ashbyhq.com/acme/abc-123"
    monkeypatch.setattr(collector, "get_json", lambda _: {"jobs": [
        {"jobUrl": url, "title": "Analyst", "location": "Pune",
         "secondaryLocations": [{"location": "Mumbai, India"}], "descriptionHtml": "<p>Collect data.</p>",
         "publishedAt": "2026-12-04T02:00:00Z"},
        {"isListed": False},
    ]})
    [role] = list(collector.ashby({"slug": "acme"}))
    assert collector.location_ok(role["location"])
    assert role["reqId"] == "abc-123"
    assert role["postedDate"] == "2026-12-04"
    assert role["detail"]()["descriptionText"] == "Collect data."


def test_greenhouse_date_ignores_last_modified_timestamp(monkeypatch):
    row = {"id": 42, "updated_at": "2026-12-04T03:00:00Z"}
    monkeypatch.setattr(collector, "get_json", lambda _: {"jobs": [row], "meta": {"total": 1}})
    [role] = list(collector.greenhouse({"slug": "acme"}))
    assert role["postedDate"] is None
    row["first_published"] = "2026-11-27T03:00:00Z"
    [role] = list(collector.greenhouse({"slug": "acme"}))
    assert role["postedDate"] == "2026-11-27"


def test_smartrecruiters_paginates_without_request_country_filter(monkeypatch):
    urls = []
    def read(url):
        urls.append(url)
        offset = len(urls) - 1
        return {"content": [{"id": str(offset), "location": {"city": "Mumbai"}}], "totalFound": 2}

    monkeypatch.setattr(collector, "get_json", read)
    monkeypatch.setattr(collector, "PAUSE", 0)
    assert [r["reqId"] for r in collector.smartrecruiters({"slug": "acme"})] == ["0", "1"]
    assert "country=" not in urls[0]
    assert urls[1].endswith("&offset=1")


def test_successfactors_sitemap_keeps_role_without_title_keyword(monkeypatch):
    job_url = "https://jobs.example.test/job/Mumbai-Commercial-Associate/123/"
    page = f"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
       <url><loc>{job_url}</loc></url>
    </urlset>"""
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    [job] = list(collector.sf_rss({"public_route": "sitemap", "host": "jobs.example.test"}))
    assert job["title"] == "Commercial Associate"
    assert job["applyLink"] == job_url


def test_employer_hosted_smartrecruiters_inventory_uses_employer_rate_lane():
    employer_board = {"type": "smartrecruiters", "public_board": "hm",
                      "career_url": "https://career.hm.com/in-en/search/"}
    assert collector.source_host(employer_board) == "career.hm.com"
    assert collector.source_host({"type": "smartrecruiters"}) == "api.smartrecruiters.com"


def test_amazon_pages_metro_inventory_and_keeps_jobs_without_keywords(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    calls = []
    rows = [{"id_icims": str(i), "job_path": f"/jobs/{i}", "title": "Commercial Associate",
             "location": "Mumbai", "description": "Build SQL dashboards"} for i in (1, 2)]
    pages = {("Mumbai", "0"): rows[:1], ("Mumbai", "1"): rows[1:],
             ("Navi Mumbai", "0"): rows[:1], ("Thane", "0"): []}

    def read(url):
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        assert query["base_query"] == [""]
        city, offset = query["city"][0], query["offset"][0]
        calls.append((city, offset))
        return {"jobs": pages[city, offset], "hits": {"Mumbai": 2, "Navi Mumbai": 1, "Thane": 0}[city]}

    monkeypatch.setattr(collector, "get_json", read)
    monkeypatch.setattr(collector, "PAUSE", 0)
    jobs = list(collector.amazon({}))
    assert [job["reqId"] for job in jobs] == ["1", "2"]
    assert all("SQL" in job["detail"]()["descriptionText"] for job in jobs)
    assert calls == list(pages)
