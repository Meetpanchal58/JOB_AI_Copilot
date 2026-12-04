from collector.portal_probe import extract_postings, registry

def test_registry_preserves_unconfigured_and_excludes_disabled():
    rows = list(registry({"companies": [{"name": "A", "type": "none"},
                                        {"name": "B", "type": "lever", "enabled": False}]}))
    assert [r["company"] for r in rows] == ["A"]
    assert not rows[0]["verified"]

def test_jsonld_graph_and_invalid_blocks():
    rows = extract_postings(['invalid', '{"@graph":[{"@type":"Organization"},{"@type":["Thing","JobPosting"],"title":"Analyst"}]}'])
    assert len(rows) == 1
    assert rows[0]["title"] == "Analyst"


def test_collector_reads_job_posting_from_jsonld_graph():
    from collector.collector import jsonld_posting

    page = '<script type="application/ld+json">{"@graph":[{"@type":["JobPosting"],"title":"Analyst"}]}</script>'
    assert jsonld_posting(page)["title"] == "Analyst"


def test_robots_follows_canonical_www_redirect_and_keeps_exclusions(monkeypatch):
    import io
    from urllib.error import HTTPError
    from collector import portal_probe as p
    calls = []
    class Opener:
        def open(self, req, **kwargs):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise HTTPError(req.full_url, 301, 'Moved', {'Location': 'https://www.example.com/robots.txt'}, io.BytesIO())
            return io.BytesIO(b'User-agent: *\nDisallow: /private\n')
    monkeypatch.setattr(p, 'build_opener', lambda *_: Opener())
    rules = p.read_robots('https://example.com')
    assert not rules.can_fetch(p.PROBE_AGENT, 'https://example.com/private/jobs')
    assert rules.can_fetch(p.PROBE_AGENT, 'https://example.com/careers')
    assert len(calls) == 2


def test_robots_rejects_redirect_to_home_and_html_policy(monkeypatch):
    import io
    import pytest
    from urllib.error import HTTPError
    from collector import portal_probe as p
    class Opener:
        def open(self, req, **kwargs):
            raise HTTPError(req.full_url, 302, 'Moved', {'Location': '/'}, io.BytesIO())
    monkeypatch.setattr(p, 'build_opener', lambda *_: Opener())
    with pytest.raises(OSError, match='canonical policy'):
        p.read_robots('https://example.com')
    class Html:
        def open(self, req, **kwargs):
            return io.BytesIO(b'<!DOCTYPE html><html>Not a policy</html>')
    monkeypatch.setattr(p, 'build_opener', lambda *_: Html())
    with pytest.raises(OSError, match='returned HTML'):
        p.read_robots('https://example.com')


def test_robots_specific_rules_query_anchors_and_advertised_maps():
    from collector.portal_probe import PathRobotParser, PROBE_AGENT

    rules = PathRobotParser()
    rules.parse("""
User-agent: *
Disallow: /careers/
Allow: /careers/jobs/public/
Disallow: /careers/jobs/*?private=1$
Allow: /careers/jobs/public/detail?private=1$
Disallow: /career%2Fhidden
Sitemap: https://example.com/careers/job-sitemap.xml
""".splitlines())
    assert not rules.can_fetch(PROBE_AGENT, "https://example.com/careers/search")
    assert rules.can_fetch(PROBE_AGENT, "https://example.com/careers/jobs/public/opening")
    assert not rules.can_fetch(PROBE_AGENT, "https://example.com/careers/jobs/public/opening?private=1")
    assert rules.can_fetch(PROBE_AGENT, "https://example.com/careers/jobs/public/detail?private=1")
    assert not rules.can_fetch(PROBE_AGENT, "https://example.com/career%2fhidden")
    assert rules.can_fetch(PROBE_AGENT, "https://example.com/career/hidden")
    assert rules.site_maps() == ["https://example.com/careers/job-sitemap.xml"]


def test_robots_merges_matching_agent_groups_and_prefers_allow_on_tie():
    from collector.portal_probe import PathRobotParser, PROBE_AGENT

    rules = PathRobotParser()
    rules.parse("""
User-agent: *
Disallow: /
User-agent: Job-Feed-Collector
Disallow: /private
Disallow: /shared
Crawl-delay: 2
User-agent: job-feed-collector
Allow: /shared
Disallow: /other
Crawl-delay: 5
""".splitlines())
    assert not rules.can_fetch(PROBE_AGENT, "https://example.com/private")
    assert not rules.can_fetch(PROBE_AGENT, "https://example.com/other")
    assert rules.can_fetch(PROBE_AGENT, "https://example.com/shared")
    assert rules.crawl_delay(PROBE_AGENT) == 5


def test_robots_request_accepts_plain_text_and_reports_policy(monkeypatch):
    import io
    from collector import portal_probe as p
    seen, policies = [], []

    class Opener:
        def open(self, req, timeout):
            seen.append(req.get_header('Accept'))
            return io.BytesIO(b'User-agent: *\nDisallow: /x\n')

    monkeypatch.setattr(p, 'build_opener', lambda *a: Opener())
    rules = p.read_robots('https://example.com', on_policy=policies.append)
    assert seen == ['text/plain, */*;q=0.8']
    assert policies == ['User-agent: *\nDisallow: /x\n']
    assert not rules.can_fetch(p.PROBE_AGENT, 'https://example.com/x')


def test_pending_audit_checks_enabled_pending_urls_and_reports_restrictions(monkeypatch):
    from collector import collector, portal_probe

    config = {"companies": [
        {"name": "Readable", "type": "none", "career_url": "https://first.example/jobs"},
        {"name": "Blocked", "type": "none", "career_url": "https://second.example/jobs"},
        {"name": "Disabled", "type": "none", "enabled": False},
        {"name": "Active", "type": "workday"},
    ]}

    def http(url, **kwargs):
        if "second.example" in url:
            raise collector.PortalRestricted("robots policy")
        assert url == "https://first.example/jobs"
        return 200, '<script type="application/ld+json">{"@type":"JobPosting","title":"Analyst"}</script>'

    monkeypatch.setattr(collector, "http", http)
    first, second = portal_probe.audit_pending(config, workers=2)
    assert first["probe"] == {"state": "http_response", "status": 200, "embedded_job_postings": 1}
    assert second["probe"] == {"state": "restricted", "error": "robots policy"}
