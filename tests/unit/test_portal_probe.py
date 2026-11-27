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
