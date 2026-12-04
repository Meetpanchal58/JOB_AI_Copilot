import datetime as dt
import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

from collector import apify_workday, collector
from tools import build_feed_json


def company(index):
    return {"name": f"Employer {index}", "type": "workday",
            "host": f"employer{index}.wd1.myworkdayjobs.com", "site": "Careers"}


def posting(c, **fields):
    return {"source": "workday", "countries_derived": ["IN"], "locations_derived": ["Mumbai, India"],
            "url": f'https://{c["host"]}/en-US/Careers/job/Mumbai/Analyst_R-123',
            "date_posted": dt.date.today().isoformat(), "title": "Analyst", **fields}


def test_mixed_actor_sources_preserve_and_cache_workday_rows(monkeypatch, tmp_path):
    employer = company(1)
    name = employer["name"]
    rows = [posting(employer, source="jsonld_sitemap"), posting(employer)]

    class Opener:
        def open(self, request, timeout):
            return BytesIO(json.dumps(rows).encode())

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    cutoff = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    cache = tmp_path / "apify.json"
    statuses, roles = {name: {}}, {name: []}
    apify_workday.supplement([employer], cutoff, statuses, roles, cache, lambda: 30)
    assert statuses[name]["apify_fallback"]["batch_rows"] == 2
    assert statuses[name]["apify_fallback"]["accepted"] == 1
    assert not statuses[name]["apify_fallback"]["cached"]
    assert [row["source"] for row in roles[name]] == ["workday"]

    def reject_network(*args):
        raise AssertionError("Warm cache should not call Apify")

    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", reject_network)
    statuses, roles = {name: {}}, {name: []}
    apify_workday.supplement([employer], cutoff, statuses, roles, cache, lambda: 30)
    assert statuses[name]["apify_fallback"]["cached"]
    assert statuses[name]["apify_fallback"]["accepted"] == 1


def test_corrected_company_alias_requeries_cached_empty_result(monkeypatch, tmp_path):
    employer = company(1)
    name = employer["name"]
    corrected = {**employer, "apify_company": "Indexed employer name"}
    calls = []

    def fetch(aliases, days, timeout):
        calls.append(aliases)
        return [posting(employer)] if aliases == [corrected["apify_company"]] else []

    monkeypatch.setenv("APIFY_TOKEN", "mock")
    monkeypatch.setattr(apify_workday, "fetch", fetch)
    cutoff = dt.date.today().isoformat()
    for config, cached, accepted in [(employer, False, 0), (corrected, False, 1), (corrected, True, 1)]:
        statuses, roles = {name: {"state": "blocked"}}, {name: []}
        apify_workday.supplement([config], cutoff, statuses, roles, tmp_path / "cache.json", lambda: 30)
        fallback = statuses[name]["apify_fallback"]
        assert (fallback["cached"], fallback["accepted"]) == (cached, accepted)
        if accepted:
            role, = roles[name]
            assert role["company"] == name and role["liveStatusUnverified"]
    assert calls == [[name], [corrected["apify_company"]]]


def test_all_eligible_workday_companies_and_24h_cache(monkeypatch, tmp_path, capsys):
    companies = [company(i) for i in range(29)]
    companies += [{"name": "Other ATS", "type": "lever"}, {**company(29), "enabled": False}]
    registry = tmp_path / "companies.json"
    registry.write_text(json.dumps({"companies": companies}))
    monkeypatch.setattr(collector, "CONFIG", registry)
    monkeypatch.setenv("APIFY_TOKEN", "mock")
    monkeypatch.delenv("APIFY_WORKDAY_FALLBACK", raising=False)
    cache = tmp_path / "cache.json"
    clock = [100_000]
    monkeypatch.setattr(apify_workday.time, "time", lambda: clock[0])
    calls = []

    def native(c, cutoff, st, roles):
        if c["name"] in {"Employer 0", "Other ATS"}:
            st["listed"] = 1
            return
        if c["name"] == "Employer 1":
            st["listed"] = st["kept"] = 1
            roles.append({"company": c["name"], "reqId": "native-id", "applyLink": posting(c)["url"]})
        if c["name"] == "Employer 26":
            raise collector.CollectionDeadline("test")
        if c["name"] == "Employer 27":
            raise RuntimeError("Workday listing HTTP 503")
        raise collector.Blocked("test")

    def fetch(names, days, timeout):
        calls.append(names)
        return [posting(c) for c in companies[:29] if c["name"] in names]

    monkeypatch.setattr(collector, "collect_with_fallback", native)
    monkeypatch.setattr(collector, "pause", lambda _: None)
    monkeypatch.setattr(apify_workday, "fetch", fetch)
    status = collector.collect(7, deadline=0, apify_cache=cache)
    assert list(map(len, calls)) == [25, 3]
    assert "apify_fallback" not in status["Employer 0"]
    assert "apify_fallback" not in status["Other ATS"]
    assert "apify_fallback" not in status["Employer 29"]
    assert status["Employer 1"]["state"] == "partial"
    assert status["Employer 1"]["apify_fallback"]["accepted"] == 0
    assert status["Employer 28"]["state"] == "blocked"
    assert status["Employer 28"]["apify_fallback"]["accepted"] == 1
    for name in ("Employer 26", "Employer 27"):
        assert status[name]["state"] == "failed"
        assert status[name]["apify_fallback"]["accepted"] == 1
    assert len(capsys.readouterr().out.splitlines()) == 28

    clock[0] += apify_workday.CACHE_SECONDS - 1
    status = collector.collect(7, deadline=0, apify_cache=cache)
    assert status["Employer 28"]["apify_fallback"]["cached"]
    assert len(calls) == 2
    clock[0] += 1
    collector.collect(7, deadline=0, apify_cache=cache)
    assert len(calls) == 4
    monkeypatch.delenv("APIFY_TOKEN")
    status = collector.collect(7, deadline=0, apify_cache=cache)
    assert status["Employer 28"]["apify_fallback"] == {"error": "missing_token"}
    assert len(calls) == 4


def test_index_filters_and_feed_preserves_native_details(tmp_path):
    c = company(1)
    valid = posting(c)
    cutoff = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    malformed = [
        posting(c, url=valid["url"].replace(c["host"], "unrelated.example")),
        posting(c, url=valid["url"].replace("/Careers/", "/OtherEmployer/")),
        posting(c, url=valid["url"].replace("/Mumbai/", "/%2e%2e/")),
        posting(c, locations_derived=["Pune, India"]),
        posting(c, countries_derived=["US"]),
        posting(c, date_posted="2025-01-01"),
        posting(c, date_posted=(dt.date.today() + dt.timedelta(days=1)).isoformat()),
        posting(c, date_posted=dt.date.today().isoformat() + "bad"),
    ]
    assert not apify_workday.normalize(c, malformed, cutoff)
    indexed, = apify_workday.normalize(c, [posting(c, apply_url=valid["url"] + "/apply?source=tracking")], cutoff)
    assert indexed["reqId"] == "R-123"
    assert indexed["applyLink"] == valid["url"]
    assert indexed["postedDate"] == dt.date.today().isoformat()
    assert indexed["detailPending"]
    native = {**indexed, "reqId": "native-id", "descriptionText": "Official description",
              "applyLink": valid["url"]}
    for field in ("detailPending", "liveStatusUnverified", "listingProvenance"):
        del native[field]
    listings = tmp_path / "input.json"
    output = tmp_path / "feed"

    def build(row):
        listings.write_text(json.dumps([row]))
        build_feed_json.main(listings, output)
        job, = json.loads((output / "jobs.json").read_text())
        return job

    first = build(indexed)
    assert first["liveStatusUnverified"]
    pending = build({**native, "descriptionText": "", "detailPending": True})
    assert pending["id"] == first["id"]
    assert pending["liveStatusUnverified"]
    assert pending["detailPending"]
    official = build(native)
    assert official["id"] == first["id"]
    assert official["descriptionText"] == "Official description"
    assert "listingProvenance" not in official
    assert "liveStatusUnverified" not in official
    assert build(indexed) == official
    assert build(native) == official
    listings.write_text("[]")
    closure = {k: native[k] for k in ("company", "reqId", "applyLink")}
    build_feed_json.main(listings, output, closures=[{**closure, "reason": "official closure"}])
    closed, = json.loads((output / "jobs.json").read_text())
    assert closed["id"] == first["id"]
    assert closed["status"] == "closed"


def test_saturated_batch_requeries_each_company_without_crowding_out(monkeypatch, tmp_path):
    companies = [company(1), company(2)]
    monkeypatch.setenv("APIFY_TOKEN", "mock")
    calls = []

    def fetch(names, days, timeout):
        calls.append(names)
        first, second = companies
        if len(names) > 1:
            return [posting(first)] * apify_workday.ITEM_LIMIT
        return [posting(first if first["name"] in names else second)]

    monkeypatch.setattr(apify_workday, "fetch", fetch)
    statuses = {c["name"]: {} for c in companies}
    roles = {c["name"]: [] for c in companies}
    cutoff = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    apify_workday.supplement(companies, cutoff, statuses, roles, tmp_path / "cache.json", lambda: 30)
    assert calls == [["Employer 1", "Employer 2"], ["Employer 1"], ["Employer 2"]]
    assert [len(rows) for rows in roles.values()] == [1, 1]
    assert all(not status["apify_fallback"]["possibly_truncated"] for status in statuses.values())


def test_collector_script_imports_apify_with_token(tmp_path, monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "mock")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    script = Path(collector.__file__).resolve()
    subprocess.run(
        [sys.executable, str(script), "--company", "__no_matching_employer__"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )


def test_failed_split_keeps_parent_matches_without_caching_incomplete_results(monkeypatch, tmp_path):
    first, second = company(1), company(2)
    monkeypatch.setenv("APIFY_TOKEN", "mock")
    calls = []

    def fetch(names, days, timeout):
        calls.append(names)
        if len(names) == 2:
            return [posting(first)] * apify_workday.ITEM_LIMIT
        if names == [first["name"]]:
            raise TimeoutError("provider")
        return [posting(second)]

    monkeypatch.setattr(apify_workday, "fetch", fetch)
    statuses = {c["name"]: {} for c in (first, second)}
    roles = {name: [] for name in statuses}
    cutoff = dt.date.today().isoformat()
    cache = tmp_path / "cache.json"
    apify_workday.supplement([first, second], cutoff, statuses, roles, cache, lambda: 30)

    assert [len(rows) for rows in roles.values()] == [1, 1]
    fallback = statuses[first["name"]]["apify_fallback"]
    assert fallback["possibly_truncated"] is True
    assert fallback["error"] == "TimeoutError"
    assert not statuses[second["name"]]["apify_fallback"]["possibly_truncated"]

    fresh_roles = {name: [] for name in statuses}
    apify_workday.supplement([first, second], cutoff, statuses, fresh_roles, cache, lambda: 30)
    assert calls[-1] == [first["name"]]
    assert statuses[second["name"]]["apify_fallback"]["cached"] is True


def test_pwc_public_board_alias_preserves_prefixed_requisition_ids():
    registry = json.loads(Path(collector.CONFIG).read_text(encoding="utf-8"))
    pwc = next(c for c in registry["companies"] if c["name"] == "PwC")
    url = f"https://{pwc['host']}/{pwc['apify_site']}/job/Mumbai-Shivaji-Park/Consultant_DB_007244-1"
    row, = apify_workday.normalize(pwc, [posting(pwc, url=url)], dt.date.today().isoformat())
    assert row["reqId"] == "DB_007244-1"
    assert row["applyLink"] == url
    assert row["liveStatusUnverified"] is True
