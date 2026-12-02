import io
import json
import threading
from urllib.error import HTTPError

import pytest

from collector import collector


def test_parallel_collection_keeps_shared_hosts_sequential(tmp_path, monkeypatch, capsys):
    companies = [
        {"name": "First", "type": "lever", "slug": "first"},
        {"name": "Other", "type": "workday", "host": "other.example"},
        {"name": "Second", "type": "lever", "slug": "second"},
        {"name": "Manual", "type": "none"},
    ]
    config = tmp_path / "companies.json"
    config.write_text(json.dumps({"companies": companies}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "PAUSE", 0)
    different_hosts = threading.Barrier(2)
    first_finished = threading.Event()

    def adapter(company):
        name = company["name"]
        if name in {"First", "Other"}:
            different_hosts.wait(timeout=3)
        else:
            assert first_finished.is_set()
        yield {
            "title": "Data Analyst", "location": "Mumbai", "reqId": name,
            "applyLink": f"https://example.test/{name}", "postedDate": collector.today(),
            "detail": lambda: {"descriptionText": "Role details"},
        }
        if name == "First":
            first_finished.set()

    monkeypatch.setattr(collector, "ADAPTERS", {"lever": adapter, "workday": adapter})
    status_file = tmp_path / "status.json"
    statuses = collector.collect(7, status_path=status_file, workers=2)

    assert json.loads(status_file.read_text()) == statuses
    assert [statuses[name]["kept"] for name in ("First", "Other", "Second")] == [1, 1, 1]
    assert statuses["Manual"]["error"]
    assert [json.loads(line)["company"] for line in capsys.readouterr().out.splitlines()] == [
        "First", "Other", "Second",
    ]


def test_rate_limit_skips_rest_of_shared_host(tmp_path, monkeypatch):
    config = tmp_path / "companies.json"
    config.write_text(json.dumps({"companies": [
        {"name": "Limited", "type": "lever", "slug": "limited"},
        {"name": "Same host", "type": "lever", "slug": "same"},
        {"name": "Separate host", "type": "greenhouse", "slug": "separate"},
    ]}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "CHALLENGE_BACKOFF", (0.0, 0.0))
    monkeypatch.setattr(collector, "_challenge_spent", {})
    requests = []

    def urlopen(request, **_):
        url = request.full_url
        requests.append(url)
        if "limited" in url:
            raise HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())
        if "greenhouse" in url:
            response = io.BytesIO(b'{"jobs": []}')
            response.status = 200
            return response
        pytest.fail(f"Unexpected request to {url}")

    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    statuses = collector.collect(7, workers=4)

    assert "HTTP 429" in statuses["Limited"]["error"]
    assert statuses["Limited"]["state"] == "blocked"
    assert statuses["Same host"]["error"].startswith("skipped")
    assert statuses["Same host"]["state"] == "skipped"
    assert statuses["Separate host"]["error"] is None
    # The rate limit is waited out twice (bounded), then the host is reported as blocked.
    assert sum("limited" in url for url in requests) == 3
    assert len(requests) == 4
    # An empty board answered without error but is not counted as a successful collection.
    assert statuses["Separate host"]["state"] == "empty"


def test_oracle_reuses_requisition_details_across_city_results(monkeypatch):
    def get_json(url):
        if "expand=locationsFacet" in url:
            return {"items": [{"locationsFacet": [{"Name": "Thane", "Id": 1}, {"Name": "Mumbai", "Id": 2}]}]}
        return {"items": [{"requisitionList": [{"Id": 42, "Title": "Data Analyst"}], "TotalJobsCount": 1}]}

    requested_ids = []

    def detail(api, site, rid):
        requested_ids.append(rid)
        return {"open": True, "descriptionText": "One requisition across cities"}

    monkeypatch.setattr(collector, "get_json", get_json)
    monkeypatch.setattr(collector, "oracle_detail", detail)
    monkeypatch.setattr(collector, "PAUSE", 0)
    company = {"host": "jobs.example.test", "site": "Careers", "search_terms": ["Mumbai"]}

    jobs = list(collector.oracle(company))

    assert [job["reqId"] for job in jobs] == [42, 42]
    assert [job["detail"]()["descriptionText"] for job in jobs] == ["One requisition across cities"] * 2
    assert requested_ids == [42]


def test_data_engineering_and_mumbai_filters():
    for title in ("Data Engineer", "ML Engineer", "AI Engineer", "Generative AI Developer", "Business Intelligence Engineer"):
        assert collector.title_ok(title), title
    for title in ("HR Analyst", "Recruitment Analyst", "Software Engineer", "Data Entry Analyst"):
        assert not collector.title_ok(title), title
    for location in ("Navi Mumbai", "Thane", "IN-Mumbai", "Pune | Mumbai"):
        assert collector.location_ok(location)
    for location in ("Pune", "Remote - India", "Gurugram", "Elsewhere | {'city': 'Mumbai'}"):
        assert not collector.location_ok(location)

def test_explicit_closing_date():
    assert collector.closing_from_description("Application deadline: 15 December 2026") == "2026-12-15"
    assert collector.closing_from_description("Posted 15 December 2026") is None


@pytest.mark.parametrize('budget', ['invalid', -1, 0, 3601, None])
def test_bad_source_budget_does_not_interrupt_next_company(tmp_path, monkeypatch, budget):
    config = tmp_path / 'registry.json'
    config.write_text(json.dumps({'companies': [
        {'name': 'Bad', 'type': 'test', 'timeout_seconds': budget},
        {'name': 'Good', 'type': 'test', 'timeout_seconds': 600}]}))
    monkeypatch.setattr(collector, 'CONFIG', config)
    monkeypatch.setattr(collector, 'PAUSE', 0)
    observed = []
    def adapter(c):
        observed.append((c['name'], collector.remaining()))
        return iter([])
    monkeypatch.setitem(collector.ADAPTERS, 'test', adapter)
    statuses = collector.collect(7, deadline=30)
    assert statuses['Bad']['state'] == 'failed'
    assert statuses['Good']['state'] == 'empty'
    assert observed[0][0] == 'Good'
    assert 0 < observed[0][1] <= 30


def test_clean_location_drops_machine_readable_fragments():
    raw = ("Navi Mumbai, Maharashtra, India | Navi Mumbai, Maharashtra, India | "
           "{'country': 'India', 'cityState': 'Navi Mumbai, Maharashtra', 'latlong': {'lon': 73.0}}")
    assert collector.clean_location(raw) == "Navi Mumbai, Maharashtra, India"
    assert collector.clean_location("Pune") == "Pune"
    assert collector.clean_location(None) is None
    assert collector.clean_location("{'a': 1}") == ""


def _quick_config(tmp_path, monkeypatch, companies, adapters):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"companies": companies}))
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "PAUSE", 0)
    monkeypatch.setattr(collector, "ADAPTERS", adapters)


def _now():
    return collector.dt.datetime.now(collector.dt.timezone.utc)


def test_quick_mode_rechecks_only_failed_stale_new_sources_and_spares_blocked_workday(tmp_path, monkeypatch):
    fresh = _now().isoformat(timespec="seconds")
    old = (_now() - collector.dt.timedelta(hours=12)).isoformat(timespec="seconds")
    companies = [
        {"name": "Fresh", "type": "lever", "slug": "a"},
        {"name": "Stale", "type": "lever", "slug": "b"},
        {"name": "Partial", "type": "lever", "slug": "c"},
        {"name": "New", "type": "lever", "slug": "d"},
        {"name": "Stuck", "type": "workday", "host": "stuck.wd5.myworkdayjobs.com"},
        {"name": "Fresh block", "type": "workday", "host": "fresh.wd5.myworkdayjobs.com"},
    ]
    ran = []

    def adapter(company):
        ran.append(company["name"])
        return iter(())

    _quick_config(tmp_path, monkeypatch, companies, {"lever": adapter, "workday": adapter})
    previous = {
        "Fresh": {"state": "ok", "checked_at": fresh},
        "Stale": {"state": "ok", "checked_at": old},
        "Partial": {"state": "partial", "checked_at": fresh},
        "Stuck": {"state": "blocked", "checked_at": fresh, "blocked_streak": 2},
        "Fresh block": {"state": "blocked", "checked_at": fresh, "blocked_streak": 1},
    }
    status = collector.collect(7, previous=previous, mode="quick")
    assert sorted(ran) == ["Fresh block", "New", "Partial", "Stale"]
    assert "Fresh" not in status and "Stuck" not in status
    assert status["Stale"]["checked_at"]


def test_quick_mode_without_history_checks_everything(tmp_path, monkeypatch):
    ran = []
    _quick_config(tmp_path, monkeypatch, [{"name": "A", "type": "lever", "slug": "a"}],
                  {"lever": lambda c: ran.append(c["name"]) or iter(())})
    collector.collect(7, mode="quick", previous=None)
    assert ran == ["A"]


def test_collect_rejects_unknown_mode():
    with pytest.raises(ValueError):
        collector.collect(7, mode="turbo")


def test_collected_role_location_is_cleaned(tmp_path, monkeypatch, capsys):
    stub = {"title": "Data Analyst", "location": "Mumbai, India | {'city': 'Mumbai', 'lat': 1}", "reqId": "1",
            "applyLink": "https://example.test/1", "postedDate": collector.today(),
            "detail": lambda: {"descriptionText": "SQL"}}
    _quick_config(tmp_path, monkeypatch, [{"name": "A", "type": "lever", "slug": "a"}],
                  {"lever": lambda c: iter([stub])})
    collector.collect(7)
    assert json.loads(capsys.readouterr().out)["location"] == "Mumbai, India"


def test_npci_uses_published_inventory_and_secondary_locations(monkeypatch):
    from html import escape

    rows = [
        {"id": "123", "Publish": True, "Posting_Title": "Lead, Data Science",
         "City": "Hyderabad", "Job_Location": ["Mumbai", "Hyderabad"],
         "Date_Opened": "2026-11-27", "Job_Description": "<p>Build models.</p>"},
        {"id": "124", "Publish": False},
    ]
    page = f'<input type="hidden" value="{escape(json.dumps(rows), quote=True)}" id="jobs">'
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, page))
    [job] = collector.npci({"career_url": "https://careers.example.test/jobs/Careers/"})
    assert job["location"] == "Hyderabad | Mumbai"
    assert job["postedDate"] == "2026-11-27"
    assert job["applyLink"].endswith("/123/Lead-Data-Science?source=CareerSite")
    assert job["detail"]()["descriptionText"] == "Build models."


def test_servicenow_xml_feed_checks_employer_links(monkeypatch):
    feed = """<source><publisher>ServiceNow</publisher><job>
      <title>Data Analyst</title><apijobid>123</apijobid>
      <url>https://careers.example.test/jobs/123/data-analyst/</url>
      <city>Mumbai</city><state>Maharashtra</state><country>India</country>
      <date>Fri, 27 Nov 2026 10:21:02 GMT</date>
      <description><![CDATA[<p>Build reports.</p>]]></description>
    </job></source>"""
    company = {"host": "careers.example.test"}
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, feed))
    [job] = collector.servicenow(company)
    assert job["location"] == "Mumbai, Maharashtra, India"
    assert job["postedDate"] == "2026-11-27"
    assert job["detail"]()["descriptionText"] == "Build reports."
    feed = feed.replace("https://careers.example.test", "https://other.example.test")
    with pytest.raises(ValueError, match="invalid fields"):
        list(collector.servicenow(company))


def test_crisil_uses_filtered_total_for_overlapping_locations(monkeypatch):
    inventory = {"totalCount": 3, "facets": {"Location": [
        {"key": "Mumbai", "doc_count": 2}, {"key": "Thane", "doc_count": 1},
        {"key": "Pune", "doc_count": 2},
    ]}}
    first = {"id": 1, "jobUrl": "analyst", "jobTitle": "Analyst", "location": "Mumbai; Thane",
             "status": 1, "displayStatus": "Open", "longDescription": "<p>Analyze data.</p>"}
    second = {**first, "id": 2, "jobUrl": "manager", "displayStatus": "Closed"}
    requests = []

    def search(company, offset, branches, *, facet="Branch"):
        requests.append((offset, branches, facet))
        if not branches:
            return inventory
        return {"totalCount": 2, "data": [{"_source": (first, second)[offset]}],
                "hasMoreData": offset == 0}

    monkeypatch.setattr(collector, "zwayam_search", search)
    monkeypatch.setattr(collector, "PAUSE", 0)
    [job] = collector.crisil({"career_url": "https://careers.example.test/crisil"})
    assert requests == [(0, [], "Branch"), (0, ["Mumbai", "Thane"], "Location"), (1, ["Mumbai", "Thane"], "Location")]
    assert job["applyLink"] == "https://careers.example.test/crisil/jobview/analyst?id=1"
    assert job["postedDate"] is None
    assert job["detail"]()["descriptionText"] == "Analyze data."


def test_hdfc_life_reads_public_listing_and_matching_job_description(monkeypatch):
    import base64

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    token = "0" * 32
    iv = b"fake-test-iv"
    iv_b64 = base64.b64encode(iv).decode()
    cipher = AESGCM(token.encode())
    script = f'''
        var jobCardToken = "{token}"; var jobCardIv = "{iv_b64}";
        var jobDetails = "{token}"; var jobResultIv = "{iv_b64}";
        var jobCardReqBody = `{{"jobRole": "All", "locationParam": []}}`;
    '''
    monkeypatch.setattr(collector, "http", lambda *args, **kwargs: (200, script))

    def portal(url, body):
        params = json.loads(cipher.decrypt(iv, base64.b64decode(body["payload"]), None))
        if url.endswith("/get-open-requisition"):
            assert params == {"jobRole": "All", "locationParam": []}
            result = {"results": [{"REQUISITION": {"results": [
                {"REQID": "123", "CITY": "Mumbai", "LOC_NAME": "BKC",
                 "DESIGNATION": "Data Scientist", "JOB_ROLE": "Technology"}
            ]}}]}
        else:
            assert url.endswith("/get-job-descriptions")
            assert params == {"reqId": "123"}
            result = {"REQID": "123", "JOBDESCRIPTION": {"results": [
                {"HEADER": "Responsibilities", "VALUE": "<p>Build models.</p>"}
            ]}}
        payload = base64.b64encode(cipher.encrypt(iv, json.dumps({"results": result}).encode(), None)).decode()
        return {"data": {"token": token, "iv": iv_b64, "payload": payload}}

    monkeypatch.setattr(collector, "get_json", portal)
    [job] = collector.hdfc_life({
        "career_url": "https://example.test/hdfc-careers/find-your-fit.html", "api_host": "api.example.test"
    })
    assert job["location"] == "Mumbai | BKC"
    assert job["applyLink"].endswith("jobRole=Technology&location=&reqId=123")
    assert job["detail"]()["descriptionText"] == "Responsibilities\nBuild models."


def test_verified_fallback_retains_company_and_records_active_source(monkeypatch):
    primary = {"name": "Employer", "type": "workday", "host": "primary.test", "target": True,
               "fallbacks": [{"type": "structured_search", "host": "untested.test"},
                             {"type": "structured_search", "host": "alternative.test", "verified": True}]}
    calls = []

    def collect(config, cutoff, status, roles):
        calls.append(config["host"])
        if config["type"] == "workday":
            raise collector.Blocked("HTTP 429 from primary.test")
        assert config["name"] == "Employer" and config["target"] is True
        status.update(listed=1, kept=1, in_cities=1, closures=[{"reqId": "R1"}])
        roles.append({"reqId": "R2"})

    monkeypatch.setattr(collector, "collect_company", collect)
    status, roles = {"listed": 0, "type": "workday"}, []
    collector.collect_with_fallback(primary, "2026-11-23", status, roles)
    assert calls == ["primary.test", "alternative.test"]
    assert status["active_source"] == "structured_search"
    assert "HTTP 429" in status["primary_error"]
    assert "closures" not in status
    assert roles == [{"reqId": "R2"}]


def test_fallback_does_not_retry_blocked_host_or_replace_partial_inventory(monkeypatch):
    company = {"name": "Employer", "type": "workday", "host": "primary.test",
               "fallbacks": [{"type": "structured_search", "host": "primary.test", "verified": True}]}
    calls = []

    def collect(config, cutoff, status, roles):
        calls.append(config["type"])
        raise collector.Blocked("HTTP 403 challenge")

    monkeypatch.setattr(collector, "collect_company", collect)
    for listed in (0, 1):
        with pytest.raises(collector.Blocked):
            collector.collect_with_fallback(company, "2026-11-23", {"listed": listed}, [])
    assert calls == ["workday", "workday"]


def test_sitemap_connector_uses_jsonld_fields_and_skips_unrelated_urls(monkeypatch):
    root = "https://careers.example.test"
    sitemap = root + "/jobs.xml"
    nested = root + "/jobs-part.xml"
    job = root + "/job/123"
    pages = {
        sitemap: f"<sitemapindex><sitemap><loc>{nested}</loc></sitemap></sitemapindex>",
        nested: f"<urlset><url><loc>{job}</loc></url><url><loc>{root}/company</loc></url>"
                "<url><loc>https://other.example.test/job/124</loc></url></urlset>",
        job: '<script type="application/ld+json">' + json.dumps({
            "@type": "JobPosting", "title": "Analyst", "identifier": {"value": "R123"}, "datePosted": "2026-11-26",
            "description": "<p>Analyze datasets</p>", "jobLocation": {"address": {"addressLocality": "Mumbai"}}
        }) + "</script>",
    }
    monkeypatch.setattr(collector, "http", lambda url, **kw: (200, pages[url]))
    monkeypatch.setattr(collector, "PAUSE", 0)
    [stub] = collector.sitemap_jsonld({"host": "careers.example.test", "sitemap_url": sitemap, "job_path": r"/job/\d+"})
    assert stub["reqId"] == "R123"
    assert stub["postedDate"] == "2026-11-26"
    assert stub["location"] == "Mumbai"
    assert stub["applyLink"] == job
    assert stub["detail"]()["descriptionText"] == "Analyze datasets"


def test_headcount_fallback_preserves_official_priority_and_canonical_ids(monkeypatch):
    monkeypatch.setenv("HEADCOUNT_LABS_STAGING", "1")
    monkeypatch.setenv("HEADCOUNT_LABS_API_KEY", "test-key")
    company = {"name": "Baker Hughes", "type": "workday", "host": "example.test"}
    cutoff = "2026-11-25"
    calls = []

    def blocked(_):
        raise collector.Blocked("primary blocked")

    def page(url, **kwargs):
        calls.append(url)
        assert kwargs["headers"]["Authorization"] == "Bearer test-key"
        if "city=Thane" in url:
            return 200, json.dumps({"data": []})
        posting = {
            "source": "directemployers", "source_posted_at": "2026-11-27T00:00:00Z",
            "posting_url": "https://bakerhughes.dejobs.org/navi-mumbai-ind/job",
            "application_url": "https://careers.bakerhughes.com/global/en/job/R171750",
        }
        job = {"title": {"value": "Manufacturing Specialist"}, "description": {"value": "Job description"},
               "locations": [{"value": {"city": "Navi Mumbai", "country": "IN"}}], "postings": [posting]}
        return 200, json.dumps({"data": [job, job]})

    monkeypatch.setitem(collector.ADAPTERS, "workday", lambda _: iter(()))
    monkeypatch.setattr(collector, "http", page)
    status, roles = {"listed": 0, "in_cities": 0, "kept": 0}, []
    collector.collect_with_fallback(company, cutoff, status, roles)
    assert not calls

    monkeypatch.setitem(collector.ADAPTERS, "workday", blocked)
    collector.collect_with_fallback(company, cutoff, status, roles)
    assert len(calls) == 2
    assert status["active_source"] == "headcount"
    assert [role["officialReqId"] for role in roles] == ["R171750"]
    assert roles[0]["descriptionText"] == "Job description"
    assert collector.headcount_application("https://wd3.myworkdaysite.com/recruiting/other/External/job/Mumbai/job_R-123",
                                           "Mondelez") is None


def test_workday_shared_html_detail_requires_matching_requisition(monkeypatch):
    base = "https://example.test/wday/cxs/example/External"
    public = "https://example.test/en-US/External"
    path = "/job/Mumbai/Analyst_R1"
    calls = []
    posting = {"@type": "JobPosting", "title": "Analyst", "identifier": {"value": "R1"},
               "datePosted": "2026-12-01", "description": "Analyze data."}

    def request(url, **kwargs):
        calls.append(url)
        if url == base + path:
            return 200, '{"jobPostingInfo": {}}'
        return 200, f'<script type="application/ld+json">{json.dumps(posting)}</script>'

    monkeypatch.setattr(collector, "http", request)
    detail = collector.workday_detail(base, path, public, "R1")
    assert detail["descriptionText"] == "Analyze data."
    assert detail["postedDate"] == "2026-12-01"
    assert calls == [base + path, public + path]

    posting["identifier"]["value"] = "R2"
    with pytest.raises(ValueError, match="matching requisition"):
        collector.workday_detail(base, path, public, "R1")

    calls.clear()

    def blocked(url, **kwargs):
        calls.append(url)
        raise collector.Blocked("HTTP 429")

    monkeypatch.setattr(collector, "http", blocked)
    with pytest.raises(collector.Blocked, match="HTTP 429"):
        collector.workday_detail(base, path, public, "R1")
    assert calls == [base + path]


@pytest.mark.parametrize("info, expected_open", [
    ({"jobDescription": "Complete API description", "canApply": True}, True),
    ({"canApply": False}, False),
    ({"endDate": "2000-01-01"}, False),
])
def test_workday_valid_or_closed_detail_does_not_request_html(monkeypatch, info, expected_open):
    base = "https://example.test/wday/cxs/example/External"
    path = "/job/Mumbai/Analyst_R1"

    def request(url, **kwargs):
        assert url == base + path
        return 200, json.dumps({"jobPostingInfo": info})

    monkeypatch.setattr(collector, "http", request)
    detail = collector.workday_detail(base, path, "https://example.test/en-US/External", "R1")
    assert detail["open"] is expected_open


def test_scoped_official_fallback_reports_partial_coverage(monkeypatch):
    def collect(source, cutoff, status, roles):
        if source["type"] == "workday":
            raise collector.Blocked("restricted")
        status.update(listed=1, kept=1, listing_complete=True)
        roles.append({"reqId": "776641WD"})

    monkeypatch.setattr(collector, "collect_company", collect)
    company = {"name": "PwC", "type": "workday", "host": "pwc.example",
               "fallbacks": [{"type": "phenom", "host": "careers.example", "verified": True,
                              "coverage_scope": "Acceleration Centers"}]}
    status = {"type": "workday", "listed": 0, "kept": 0}
    jobs = []
    collector.collect_with_fallback(company, "2026-11-25", status, jobs)
    assert jobs == [{"reqId": "776641WD"}]
    assert status["coverage_scope"] == "Acceleration Centers"
    assert not status["listing_complete"]
    assert collector.source_state(status) == "partial"


def test_workday_liveness_check_passes_html_fallback_context(monkeypatch):
    def detail(base, path, public, req_id):
        assert base == "https://example.wd1.myworkdayjobs.com/wday/cxs/example/External"
        assert path == "/job/Mumbai/Analyst_R123"
        assert public == "https://example.wd1.myworkdayjobs.com/en-US/External"
        assert req_id == "R123"
        return {"open": True}

    monkeypatch.setattr(collector, "workday_detail", detail)
    assert collector.check_one(
        "https://example.wd1.myworkdayjobs.com/en-US/External/job/Mumbai/Analyst_R123"
    ) == (True, "")
