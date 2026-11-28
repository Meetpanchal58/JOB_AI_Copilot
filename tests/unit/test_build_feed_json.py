import json

import pytest

from tools.build_feed_json import main


@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
def test_jsonl_preserves_unicode_separators_inside_descriptions(tmp_path, separator):
    listings = tmp_path / "listings.jsonl"
    description = f"First paragraph{separator}Second paragraph"
    jobs = [
        {"company": "Example", "reqId": "1", "descriptionText": description},
        {"company": "Example", "reqId": "2", "descriptionText": "Another listing"},
    ]
    listings.write_text("\n".join(json.dumps(job, ensure_ascii=False) for job in jobs) + "\n", encoding="utf-8")

    main(listings, out=tmp_path)

    feed = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert {job["reqId"]: job["descriptionText"] for job in feed} == {"1": description, "2": "Another listing"}
    assert json.loads((tmp_path / "meta.json").read_text())["newCount"] == 2


def test_verified_posting_date_clears_unknown_flag_and_survives_failed_detail(tmp_path):
    listings = tmp_path / 'listings.jsonl'
    job = {'company': 'Acme', 'reqId': '1', 'postedDate': None, 'postingDateUnknown': True}
    listings.write_text(json.dumps(job))
    main(listings, out=tmp_path)
    listings.write_text(json.dumps({**job, 'postedDate': '2026-11-28', 'postingDateUnknown': False}))
    main(listings, out=tmp_path)
    listings.write_text(json.dumps({**job, 'detailPending': True}))
    main(listings, out=tmp_path)
    [saved] = json.loads((tmp_path / 'jobs.json').read_text())
    assert saved['postedDate'] == '2026-11-28'
    assert 'postingDateUnknown' not in saved
