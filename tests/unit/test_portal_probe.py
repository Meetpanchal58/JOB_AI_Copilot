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
