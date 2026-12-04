import json

import pytest

from tools.build_feed_json import main


@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
def test_jsonl_preserves_unicode_separators_inside_descriptions(tmp_path, separator):
    listings = tmp_path / "listings.jsonl"
    description = f"First paragraph{separator}Second paragraph"
    jobs = [
        {"company": "Example", "location": "Mumbai", "reqId": "1", "descriptionText": description},
        {"company": "Example", "location": "Mumbai", "reqId": "2", "descriptionText": "Another listing"},
    ]
    listings.write_text("\n".join(json.dumps(job, ensure_ascii=False) for job in jobs) + "\n", encoding="utf-8")

    main(listings, out=tmp_path)

    feed = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert {job["reqId"]: job["descriptionText"] for job in feed} == {"1": description, "2": "Another listing"}
    assert json.loads((tmp_path / "meta.json").read_text())["newCount"] == 2


def test_verified_posting_date_clears_unknown_flag_and_survives_failed_detail(tmp_path):
    listings = tmp_path / 'listings.jsonl'
    job = {'company': 'Acme', 'location': 'Mumbai', 'reqId': '1', 'postedDate': None, 'postingDateUnknown': True}
    listings.write_text(json.dumps(job))
    main(listings, out=tmp_path)
    listings.write_text(json.dumps({**job, 'postedDate': '2026-11-28', 'postingDateUnknown': False}))
    main(listings, out=tmp_path)
    listings.write_text(json.dumps({**job, 'detailPending': True}))
    main(listings, out=tmp_path)
    [saved] = json.loads((tmp_path / 'jobs.json').read_text())
    assert saved['postedDate'] == '2026-11-28'
    assert 'postingDateUnknown' not in saved


def test_merge_removes_old_out_of_scope_jobs(tmp_path):
    listings = tmp_path / "listings.jsonl"
    feed = tmp_path / "jobs.json"
    feed.write_text(json.dumps([
        {"id": "acme_1", "location": "Navi Mumbai", "firstSeen": "2026-11-10"},
        {"id": "acme_2", "location": "Pune", "city": "Mumbai"},
        {"id": "acme_3", "location": "Mumbai"},
    ]))
    listings.write_text(json.dumps([
        {"company": "Acme", "reqId": "3", "location": "Bengaluru"},
        {"company": "Acme", "reqId": "4", "location": "Remote India"},
    ]))

    main(listings, out=tmp_path)

    assert json.loads(feed.read_text()) == [
        {"id": "acme_1", "location": "Navi Mumbai", "city": "Mumbai", "firstSeen": "2026-11-10"}
    ]


def test_merge_excludes_retired_source_from_saved_and_incoming_jobs(tmp_path):
    listings = tmp_path / "listings.jsonl"
    feed = tmp_path / "jobs.json"
    feed.write_text(json.dumps([
        {"id": "axis-max-life_1", "company": "Axis Max Life", "location": "Mumbai"},
        {"id": "acme_1", "company": "Acme", "location": "Mumbai"},
    ]))
    listings.write_text(json.dumps([
        {"company": "AXIS MAX LIFE", "reqId": "2", "location": "Mumbai"},
    ]))

    main(listings, out=tmp_path)

    assert [job["id"] for job in json.loads(feed.read_text())] == ["acme_1"]


def test_later_index_row_cannot_replace_officially_recovered_detail(tmp_path):
    listings = tmp_path / "listings.jsonl"
    row = {"company": "Acme", "reqId": "1", "location": "Mumbai",
           "applyLink": "https://example.com/1", "listingProvenance": "apify",
           "liveStatusUnverified": True, "detailPending": True}
    listings.write_text(json.dumps(row))
    main(listings, out=tmp_path)
    main(listings, out=tmp_path, audits=[
        {"id": "acme_1", "applyLink": row["applyLink"], "detailAuditAt": "2026-12-04T12:00:00+00:00",
         "detail": {"descriptionText": "Official job description."}, "verifiedLocation": True}
    ])
    main(listings, out=tmp_path)
    [saved] = json.loads((tmp_path / "jobs.json").read_text())
    assert saved["descriptionText"] == "Official job description."
    assert not saved.get("liveStatusUnverified") and not saved.get("detailPending")
