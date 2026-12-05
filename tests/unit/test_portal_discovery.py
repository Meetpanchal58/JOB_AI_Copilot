import json

import pytest

from collector import portal_discovery as discovery

ROOT = "https://acme.example/"
CAREER = ROOT + "careers"
BOARD = "https://job-boards.greenhouse.io/acme"
DETAIL = BOARD + "/jobs/123"
API = discovery.board_api(BOARD)[0]


def fixture(rows):
    pages = {
        ROOT: '<a href="/careers">Careers</a>',
        CAREER: f'<a href="{BOARD}">Current openings</a>',
        API: json.dumps({"jobs": rows, "meta": {"total": len(rows)}}),
        DETAIL: "<title>Data Analyst at Acme</title>",
    }
    return lambda url: (200, pages[url], None) if url in pages else (404, "", None)


def posting():
    return {"title": "Data Analyst", "id": 123, "location": {"name": "Mumbai, India"},
            "content": "<p>Build and maintain datasets</p>", "absolute_url": DETAIL}


def test_reviewed_official_site_validates_native_adapter():
    queries = []
    result = discovery.discover("Acme", website=ROOT, search=lambda q: queries.append(q) or [],
                                fetch=fixture([posting()]))
    assert queries == [f"Acme {suffix}" for suffix in discovery.QUERIES]
    assert result.validation_status == "verified"
    assert result.public_api_endpoint == API
    assert result.careers_landing_url == CAREER
    assert result.total_jobs_discovered == result.india_jobs_discovered == 1
    assert result.configuration["slug"] == "acme"
    assert result.last_verified_at


def test_search_inference_returns_candidate_without_registry_activation():
    hits = [{"url": CAREER, "title": "Acme Careers"}, {"url": BOARD, "title": "Acme Jobs"}]
    result = discovery.discover("Acme", search=lambda _: hits, fetch=fixture([posting()]))
    assert result.validation_status == "partially_verified"
    assert result.job_listing_url == BOARD
    assert result.configuration is None


def test_genuine_empty_api_and_failed_sample_are_distinct():
    empty = discovery.discover("Acme", website=ROOT, search=lambda _: [], fetch=fixture([]))
    broken = discovery.discover("Acme", website=ROOT, search=lambda _: [],
                                fetch=fixture([{**posting(), "absolute_url": BOARD + "/jobs/404"}]))
    assert empty.validation_status == "no_openings" and empty.total_jobs_discovered == 0
    assert broken.validation_status == "partially_verified" and broken.configuration is None


def test_blocked_path_does_not_fall_back_to_browser():
    def fetch(url):
        if url == CAREER:
            raise discovery.Restricted("robots exclusion")
        return fixture([])(url)

    result = discovery.discover("Acme", website=ROOT, search=lambda _: [], fetch=fetch,
                                browser=lambda _: pytest.fail("browser must not retry restricted path"))
    assert result.validation_status == "blocked"


def test_search_result_and_unrelated_redirect_do_not_authorize_third_party():
    landing = '<a href="https://linkedin.com/jobs/acme">Jobs</a>'
    result = discovery.discover("Acme", website=ROOT,
                                search=lambda _: [{"url": BOARD, "title": "Acme jobs"}],
                                fetch=lambda url: (200, landing, None))
    assert result.job_listing_url is None
    assert result.configuration is None


def test_registry_apply_preserves_existing_source_on_failed_rediscovery(monkeypatch, tmp_path, capsys):
    registry = tmp_path / "registry.json"
    cache = tmp_path / "cache.json"
    original = {"companies": [{"name": "Acme", "type": "none"}]}
    registry.write_text(json.dumps(original))
    monkeypatch.setattr(discovery, "discover", lambda *a, **kw: discovery.DiscoveryResult("Acme"))
    args = ["--company", "Acme", "--registry", str(registry), "--cache", str(cache), "--apply", "--force"]
    discovery.main(args)
    assert json.loads(registry.read_text()) == original
    monkeypatch.setattr(discovery, "discover", lambda *a, **kw: discovery.DiscoveryResult(
        "Acme", official_website=ROOT, validation_status="verified",
        configuration={"type": "greenhouse", "slug": "acme", "verified": True}))
    discovery.main(args)
    assert json.loads(registry.read_text())["companies"][0]["slug"] == "acme"
    capsys.readouterr()


def test_health_counts_distinct_runs_before_rediscovery(monkeypatch, tmp_path):
    registry = tmp_path / "registry.json"
    cache = tmp_path / "cache.json"
    status = tmp_path / "status.json"
    registry.write_text(json.dumps({"companies": [{"name": "Acme", "type": "lever"}]}))
    status.write_text('{"Acme":{"state":"failed"}}')
    calls = []
    monkeypatch.setattr(discovery, "discover", lambda company, **kw: calls.append(company) or discovery.DiscoveryResult(company))
    args = ["--health", str(status), "--registry", str(registry), "--cache", str(cache)]
    discovery.main(args)
    discovery.main(args)
    assert calls == []
    stamp = status.stat().st_mtime_ns + 1_000_000
    discovery.os.utime(status, ns=(stamp, stamp))
    discovery.main(args)
    assert calls == ["Acme"]


def test_wikidata_matches_exact_name_and_rejects_ambiguous_claims():
    hits = {"search": [{"id": "Q1", "label": "Acme"}, {"id": "Q2", "label": "Acme Holdings"}]}
    site = {"mainsnak": {"datavalue": {"value": ROOT}}, "rank": "normal"}
    entities = {"entities": {"Q1": {"claims": {"P856": [site]}}}}
    def request(**params):
        if params["action"] == "wbsearchentities":
            return hits
        assert params["ids"] == "Q1"
        return entities
    assert discovery.wikidata_website("Acme (India)", request=request) == ("Q1", ROOT)
    entities["entities"]["Q1"]["claims"]["P856"].append(
        {"mainsnak": {"datavalue": {"value": "https://acme-other.example/"}}}
    )
    assert discovery.wikidata_website("Acme", request=request) is None


def test_wikidata_lead_cannot_activate_an_adapter(monkeypatch):
    monkeypatch.setattr(discovery, "wikidata_website", lambda _: ("Q1", ROOT))
    result = discovery.discover_from_wikidata("Acme", fetch=fixture([posting()]))
    assert result.validation_status == "partially_verified"
    assert result.total_jobs_discovered == 1
    assert result.configuration is None
    assert result.last_verified_at is None
    assert result.verification_evidence[0]["reference"] == "https://www.wikidata.org/wiki/Q1"


def test_blocked_listing_can_lead_to_permitted_job_sitemap_sample():
    job = CAREER + "/jobs/123"
    sitemap = ROOT + "sitemap.xml"
    nested = ROOT + "job-sitemap.xml"
    pages = {
        ROOT: f'<a href="{CAREER}">Careers</a>',
        sitemap: f"<sitemapindex><sitemap><loc>{nested}</loc></sitemap></sitemapindex>",
        nested: f"<urlset><url><loc>{job}</loc></url></urlset>",
        job: '<script type="application/ld+json">' + json.dumps({
            "@type": "JobPosting", "title": "Analyst", "identifier": {"value": "123"},
            "description": "Analyze data", "jobLocation": {"address": {"addressLocality": "Mumbai"}}
        }) + "</script>",
    }
    calls = []

    def fetch(url):
        calls.append(url)
        if url == CAREER:
            raise discovery.Restricted("robots.txt excludes this path")
        return 200, pages[url], None

    result = discovery.discover("Acme", website=ROOT, search=lambda _: [], fetch=fetch)
    assert result.validation_status == "partially_verified"
    assert result.job_listing_url == job
    assert result.configuration is None
    assert calls.count(CAREER) == 1


def test_discovers_workday_and_verifies_listing_with_matching_detail():
    board = "https://acme.wd5.myworkdayjobs.com/en-US/External"
    api = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External/jobs"
    detail = api.removesuffix("/jobs") + "/job/Mumbai/Analyst_R1"

    def fetch(url, payload=None):
        if url == ROOT:
            return 200, f'<a href="{board}">Apply</a>', None
        if url == api:
            assert payload["searchText"] == "Mumbai"
            return 200, json.dumps({"total": 1, "jobPostings": [{
                "externalPath": "/job/Mumbai/Analyst_R1", "title": "Analyst", "bulletFields": ["R1"]
            }]}), None
        if url == detail:
            return 200, json.dumps({"jobPostingInfo": {
                "jobReqId": "R1", "location": "Mumbai", "jobDescription": "Analyze data", "canApply": True
            }}), None
        return 404, "", None

    result = discovery.discover("Acme", website=ROOT, search=lambda _: [], fetch=fetch)
    assert result.ats_provider == "workday"
    assert result.public_api_endpoint == api
    assert result.total_jobs_discovered == 1
    assert result.validation_status == "partially_verified"
    assert result.configuration is None
    assert any(event.get("requisition_id") == "R1" for event in result.verification_evidence)


@pytest.mark.parametrize("url, expected", [
    ("https://jj.wd5.myworkdayjobs.com/JJ", "https://jj.wd5.myworkdayjobs.com/wday/cxs/jj/JJ/jobs"),
    ("https://wd1.myworkdaysite.com/recruiting/acme/External", "https://wd1.myworkdaysite.com/wday/cxs/acme/External/jobs"),
    ("https://jobs.smartrecruiters.com/Acme", "https://api.smartrecruiters.com/v1/companies/Acme/postings?limit=100&offset=0"),
])
def test_native_board_routes(url, expected):
    assert discovery.board_api(url)[0] == expected


def test_supplied_ashby_board_is_verified_without_search():
    board = "https://jobs.ashbyhq.com/acme"
    job = f"{board}/e1ce-123"
    api = "https://api.ashbyhq.com/posting-api/job-board/acme"
    pages = {
        api: json.dumps({"jobs": [
            {"title": "Data Analyst", "location": "Pune", "secondaryLocations": [{"location": "Mumbai"}],
             "jobUrl": job, "descriptionPlain": "Analyze sales", "isListed": True},
            {"title": "Unlisted", "jobUrl": f"{board}/xyz", "isListed": False},
        ]}),
        job: "<title>Data Analyst at Acme</title>",
    }

    def fetch(url):
        return (200, pages[url], None) if url in pages else (404, "", None)

    result = discovery.discover("Acme", career_url=board, fetch=fetch,
                                search=lambda _: pytest.fail("official URL should avoid search"))
    assert result.validation_status == "verified"
    assert result.configuration["type"] == "ashby"
    assert result.official_website is None
    assert result.total_jobs_discovered == 1
    assert result.supported_locations == ["Pune | Mumbai"]


def test_health_apply_adds_verified_fallback_without_replacing_primary(monkeypatch, tmp_path):
    registry = tmp_path / "registry.json"
    cache = tmp_path / "cache.json"
    status = tmp_path / "status.json"
    original = {"name": "Acme", "type": "lever", "slug": "old", "career_url": CAREER, "target": True}
    registry.write_text(json.dumps({"companies": [original]}))
    status.write_text(json.dumps({"Acme": {"state": "failed", "career_url": ROOT + "new-careers"}}))
    replacement = {"type": "greenhouse", "slug": "acme", "career_url": BOARD, "verified": True}
    monkeypatch.setattr(discovery, "discover", lambda *a, **kw: discovery.DiscoveryResult(
        "Acme", validation_status="verified", configuration=replacement))
    args = ["--health", str(status), "--registry", str(registry), "--cache", str(cache), "--apply"]
    discovery.main(args)
    discovery.main(args)
    assert json.loads(registry.read_text())["companies"] == [{**original, "fallbacks": [replacement]}]
