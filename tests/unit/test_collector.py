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
