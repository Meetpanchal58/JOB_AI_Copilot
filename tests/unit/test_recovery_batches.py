import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from collector import collector


@pytest.mark.parametrize("has_listing_date", [True, False])
def test_godrej_routine_collection_uses_official_listing_date(monkeypatch, tmp_path, capsys, has_listing_date):
    registry = json.loads(Path(collector.CONFIG).read_text(encoding="utf-8"))
    godrej = next(source for source in registry["companies"] if source["name"] == "Godrej Consumer Products")
    assert godrej["verified"] is True
    assert godrej["enabled"] is True
    config = tmp_path / "ats_config.json"
    config.write_text(json.dumps({"companies": [godrej]}), encoding="utf-8")
    monkeypatch.setattr(collector, "CONFIG", config)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    listing_date = (date.today() - timedelta(days=2)).isoformat()
    conflicting_date = (date.today() - timedelta(days=1)).isoformat()
    job = {"jobId": "P-101683", "jobSeqNo": "GGXGGZINP101683ENIN", "title": "Analyst",
           "location": "Mumbai", "postedDate": listing_date if has_listing_date else None}
    monkeypatch.setattr(collector, "get_json", lambda *_: {
        "refineSearch": {"totalHits": 1, "data": {"jobs": [job]}}
    })
    detail = {"@type": "JobPosting", "title": "Analyst", "datePosted": conflicting_date, "description": "Analyze data"}
    detail_page = f'<script type="application/ld+json">{json.dumps(detail)}</script>'
    monkeypatch.setattr(collector, "http", lambda url, **_: (
        200, detail_page if "/job/" in url else ""
    ))

    status = collector.collect(7)[godrej["name"]]
    output = capsys.readouterr().out

    if has_listing_date:
        role = json.loads(output)
        assert (role["reqId"], role["postedDate"], role["descriptionText"]) == (
            "P-101683", listing_date, "Analyze data"
        )
        assert status["state"] == "ok"
    else:
        assert not output
        assert status["state"] == "partial"
        assert status["error"] == "ValueError: Official listing has no posting date for P-101683"


@pytest.mark.parametrize("scope, location_filter", [
    ({"country_location_id": "12"}, "locationId=12,"),
    ({"site_wide": True}, ""),
])
def test_oracle_inventory_checks_all_pages_and_secondary_locations(monkeypatch, scope, location_filter):
    config = {"host": "example.org", "site": "career", **scope}
    rows = [
        {"Id": "100", "Title": "A", "PrimaryLocation": "Kochi", "PostedDate": "2026-11-28",
         "secondaryLocations": [{"Name": "Mumbai"}]},
        {"Id": "101", "Title": "B", "PrimaryLocation": "Gurugram", "PostedDate": "2026-11-27"},
    ]
    requests = []

    def listing(url):
        assert f"siteNumber=career,{location_filter}sortBy=" in url
        requests.append(url)
        return {"items": [{"TotalJobsCount": 2, "requisitionList": [rows[len(requests) - 1]]}]}

    monkeypatch.setattr(collector, "get_json", listing)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    jobs = list(collector.oracle(config))
    assert [job["reqId"] for job in jobs] == ["100", "101"]
    assert jobs[0]["location"] == "Kochi | Mumbai"
    assert [url.rsplit("=", 1)[-1] for url in requests] == ["0", "1"]


def test_oracle_country_rejects_duplicate_ids(monkeypatch):
    config = {"host": "example.org", "site": "career", "country_location_id": "12"}
    row = {"Id": "100", "Title": "A", "PrimaryLocation": "Mumbai", "PostedDate": "2026-11-28"}
    monkeypatch.setattr(collector, "get_json", lambda _: {"items": [{"TotalJobsCount": 2, "requisitionList": [row]}]})
    monkeypatch.setattr(collector, "pause", lambda _: None)
    with pytest.raises(ValueError, match="duplicate"):
        list(collector.oracle(config))


def test_zwayam_uses_branch_location_and_posted_on(monkeypatch):
    config = {"api_host": "example.org", "company_id": "12", "career_url": "https://example.org/careers",
              "branch_pattern": "gurugram|gurgaon"}
    row = {"id": 100, "text6": "Gurugram HO", "jobUrl": "analyst", "referenceNumber": "JR-42", "jobTitle": "Analyst"}
    inventory = {"totalCount": 2, "facets": {"Branch": [
        {"key": "Mumbai", "doc_count": 1}, {"key": "Gurugram HO", "doc_count": 1}]}}
    page = {"totalCount": 1, "data": [{"_source": row}], "hasMoreData": False}

    def search(_, offset, branches):
        assert offset == 0
        if branches:
            assert branches == ["Gurugram HO"]
            return page
        return inventory

    monkeypatch.setattr(collector, "pause", lambda _: None)
    monkeypatch.setattr(collector, "zwayam_search", search)
    monkeypatch.setattr(collector, "get_json", lambda _, body: {"id": 100, "status": 1, "referenceNumber": "JR-42",
                       "createDate": "01-Jan-2026", "jobConfigurationData": {"Posted On": "28-Nov-2026"}})
    job, = collector.zwayam(config)
    assert job["location"] == "Gurugram HO"
    assert job["detail"]()["postedDate"] == "2026-11-28"
    page["hasMoreData"] = True
    with pytest.raises(ValueError, match="continuation disagrees"):
        list(collector.zwayam(config))


def zwayam_pages(modified_by_page, total):
    inventory = {"totalCount": total, "facets": {"Branch": [{"key": "Mumbai HO", "doc_count": total}]}}
    calls = []

    def search(_, offset, branches):
        if not branches:
            return inventory
        calls.append(offset)
        index = offset // 2
        rows = [{"_source": {"id": index * 10 + i, "text6": "Mumbai HO", "jobUrl": f"job-{index}-{i}",
                             "referenceNumber": f"JR-{index}-{i}", "jobTitle": "Analyst",
                             **({"modifiedDate": m} if m is not None else {})}}
                for i, m in enumerate(modified_by_page[index])]
        return {"totalCount": total, "data": rows, "hasMoreData": offset + len(rows) < total}

    return calls, search


ZWAYAM_CONFIG = {"name": "Axis", "api_host": "example.org", "company_id": "12",
                 "career_url": "https://example.org/careers", "branch_pattern": "mumbai", "_cutoff": "2026-11-22"}


def test_zwayam_stops_once_newest_first_rows_pass_the_window(monkeypatch):
    nov = lambda day: int(__import__("datetime").datetime(2026, 11, day, 12).timestamp() * 1000)  # noqa: E731
    calls, search = zwayam_pages([[nov(28), nov(25)], ["2026-11-21", nov(10)], [nov(5), nov(1)]], total=6)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    monkeypatch.setattr(collector, "zwayam_search", search)
    jobs = list(collector.zwayam(ZWAYAM_CONFIG))
    assert calls == [0, 2] and len(jobs) == 4
    assert jobs[0]["postedHint"] == "2026-11-28" and jobs[2]["postedHint"] == "2026-11-21"
    assert all(job["listingDated"] for job in jobs)


def test_zwayam_reads_every_page_without_usable_dates(monkeypatch):
    calls, search = zwayam_pages([[None, None], [None, None], [None, None]], total=6)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    monkeypatch.setattr(collector, "zwayam_search", search)
    jobs = list(collector.zwayam(ZWAYAM_CONFIG))
    assert calls == [0, 2, 4] and len(jobs) == 6
    assert not any(job["listingDated"] for job in jobs) and "postedHint" not in jobs[0]


def test_zwayam_reads_every_page_when_rows_are_out_of_order(monkeypatch):
    calls, search = zwayam_pages([["2026-11-10", "2026-11-28"], ["2026-11-27", "2026-11-01"], ["2026-10-01", "2026-09-01"]],
                                 total=6)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    monkeypatch.setattr(collector, "zwayam_search", search)
    assert len(list(collector.zwayam(ZWAYAM_CONFIG))) == 6 and calls == [0, 2, 4]


def test_undated_slow_source_is_read_in_full_once_per_window():
    import datetime as dt

    now = dt.datetime(2026, 11, 29, 12, tzinfo=dt.timezone.utc)
    config = {"name": "Axis", "full_read_hours": 24}
    recent = {"state": "ok", "checked_at": "2026-11-29T02:00:00+00:00"}
    assert collector.defer_full_read(config, recent, now)
    assert not collector.defer_full_read(config, {**recent, "checked_at": "2026-11-28T10:00:00+00:00"}, now)
    assert not collector.defer_full_read(config, {**recent, "listing_dated": True}, now)
    assert not collector.defer_full_read(config, {**recent, "state": "partial"}, now)
    assert not collector.defer_full_read({"name": "Axis"}, recent, now)
    assert not collector.defer_full_read(config, None, now)
