import json
import datetime as dt
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from collector import apify_workday


def test_deutsche_bank_fallback_site_matches_index_without_changing_native_site():
    company = {
        "name": "Deutsche Bank",
        "host": "db.wd3.myworkdayjobs.com",
        "site": "DBWebsite",
        "apify_site": "dbwebsite",
        "tenant": "db",
    }
    native = {k: v for k, v in company.items() if k != "apify_site"}
    today = dt.date.today().isoformat()
    row = {
        "source": "workday",
        "countries_derived": ["IN"],
        "locations_derived": ["Mumbai, India"],
        "title": "Product Management Senior Analyst",
        "date_posted": today,
        "apply_url": "https://db.wd3.myworkdayjobs.com/dbwebsite/job/Mumbai/Analyst_R0458006",
    }
    other_site = {**row, "apply_url": row["apply_url"].replace("/dbwebsite/", "/another-site/")}

    assert not apify_workday.normalize(native, [row], today)
    accepted, = apify_workday.normalize(company, [row, other_site], today)
    assert accepted["applyLink"] == row["apply_url"]
    assert accepted["liveStatusUnverified"] is True
    assert company["site"] == "DBWebsite"
    assert apify_workday.cache_key(company, 8) != apify_workday.cache_key(native, 8)
    changed_native_board = {**company, "site": "NewDBWebsite"}
    assert apify_workday.cache_key(company, 8) != apify_workday.cache_key(changed_native_board, 8)
    assert apify_workday.cache_key(native, 8) == apify_workday.cache_key({**native, "apify_site": None}, 8)


def test_actor_request_uses_bearer_auth_and_published_batch_schema(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")

    class Opener:
        def open(self, request, timeout):
            url = urlsplit(request.full_url)
            assert request.get_header("Authorization") == "Bearer test-token"
            assert parse_qs(url.query) == {"timeout": ["10"], "maxTotalChargeUsd": ["0.02"]}
            assert json.loads(request.data) == {
                "companies": ["One", "Two"], "countries": ["IN"],
                "locations": ["Mumbai", "Navi Mumbai", "Thane"],
                "postedWithinDays": 8, "descriptionPreview": False, "maxItems": 600,
            }
            assert timeout == 10
            return BytesIO(b'[{"source": "workday", "title": "Analyst"}]')

    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    assert apify_workday.fetch(["One", "Two"], 8, 10) == [{"source": "workday", "title": "Analyst"}]


def test_invalid_actor_response_is_rejected(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test-token")

    class Opener:
        def open(self, request, timeout):
            return BytesIO(b'[{"error": "provider error"}]')

    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    with pytest.raises(ValueError, match="Invalid Apify response"):
        apify_workday.fetch(["One"], 8, 10)


def test_fantastic_actor_isolated_from_default_batches_and_cache(monkeypatch, tmp_path):
    today = dt.date.today().isoformat()
    company = {"name": "Bayer", "host": "bayer.wd103.myworkdayjobs.com",
               "site": "Bayer_External_Career_Site", "apify_fantastic": True}
    default = {"name": "Another"}
    posting = {
        "source": "workday", "countries_derived": ["India"],
        "locations_derived": ["Thane, Maharashtra, India"], "date_posted": today,
        "title": "Marketing Manager",
        "url": "https://bayer.wd103.myworkdayjobs.com/Bayer_External_Career_Site/job/Thane/Manager_JR10002400",
    }
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            return BytesIO(json.dumps([posting] if "fantastic-jobs" in request.full_url else []).encode())

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(apify_workday.urllib.request, "build_opener", lambda _: Opener())
    cache = tmp_path / "cache.json"

    for cached in (False, True):
        statuses = {"Bayer": {}, "Another": {}}
        roles = {"Bayer": [], "Another": []}
        apify_workday.supplement([company, default], today, statuses, roles, cache, lambda: 30)
        accepted, = roles["Bayer"]
        assert accepted["reqId"] == "JR10002400"
        assert accepted["liveStatusUnverified"] is True
        assert roles["Another"] == []
        assert statuses["Bayer"]["apify_fallback"]["cached"] is cached

    standard, fantastic = requests
    assert json.loads(standard.data)["companies"] == ["Another"]
    assert json.loads(fantastic.data)["organizationSearch"] == ["Bayer"]
    assert parse_qs(urlsplit(fantastic.full_url).query)["maxTotalChargeUsd"] == ["0.06"]


def test_jobo_cache_rechecks_official_details_and_rejects_other_boards(monkeypatch, tmp_path):
    today = dt.date.today().isoformat()
    company = {"name": "Nielsen", "slug": "TheNielsenCompany", "apify_jobo_domain": "nielsen.com"}
    posting = {"source": "smartrecruiters", "external_id": "123", "title": "Analyst",
               "listing_url": "https://jobs.smartrecruiters.com/TheNielsenCompany/123-analyst",
               "date_posted": today, "locations": [{"country": "India", "city": "Mumbai"}]}
    wrong_board = {**posting, "listing_url": posting["listing_url"].replace("TheNielsenCompany", "Another")}
    wrong_id = {**posting, "external_id": "456"}
    requests = []
    validations = []

    def fetch(domains, days, timeout):
        requests.append(domains)
        return [posting, wrong_board, wrong_id]

    def verify(row):
        validations.append(row["reqId"])
        if len(validations) == 1:
            return {"title": "Official Analyst", "descriptionText": "Official description"}
        return None

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(apify_workday, "fetch_jobo", fetch)
    cache = tmp_path / "cache.json"
    for cached in (False, True):
        statuses = {"Nielsen": {"state": "blocked"}}
        roles = {"Nielsen": []}
        apify_workday.supplement([company], today, statuses, roles, cache, lambda: 30, verify_jobo=verify)
        fallback = statuses["Nielsen"]["apify_fallback"]
        assert statuses["Nielsen"]["state"] == "blocked"
        assert fallback["matched"] == 1
        assert fallback["cached"] is cached
        assert fallback["verified"] == (0 if cached else 1)
        if cached:
            assert roles["Nielsen"] == []
        else:
            accepted, = roles["Nielsen"]
            assert accepted["title"] == "Official Analyst"
            assert accepted["source"] == "smartrecruiters"

    assert requests == [["nielsen.com"]]
    assert validations == ["123", "123"]


def test_jobo_workday_rejects_conflicting_primary_location(monkeypatch, tmp_path):
    today = dt.date.today().isoformat()
    company = {"name": "General Mills", "type": "workday", "host": "genmills.wd1.myworkdayjobs.com",
               "site": "GMI_External_Careers", "apify_jobo_domain": "generalmills.com",
               "apify_primary_mumbai": True}
    board = "https://genmills.wd1.myworkdayjobs.com/GMI_External_Careers/job/"
    posting = {"source": "workday", "title": "Analyst", "date_posted": today,
               "locations": [{"country": "India", "city": "Mumbai"}]}
    rows = [{**posting, "listing_url": board + "Powai-Mumbai-MH/Analyst_101"},
            {**posting, "listing_url": board + "Bangalore-India/Analyst_102"}]

    def fetch(domains, days, timeout, *, source):
        assert (domains, source) == (["generalmills.com"], "workday")
        return rows

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(apify_workday, "fetch_jobo", fetch)
    statuses = {"General Mills": {"state": "blocked"}}
    roles = {"General Mills": []}
    apify_workday.supplement([company], today, statuses, roles, tmp_path / "cache.json", lambda: 30)
    accepted, = roles["General Mills"]
    assert accepted["reqId"] == "101"
    assert accepted["liveStatusUnverified"] is True
    assert statuses["General Mills"]["apify_fallback"]["provider"] == "jobo"


def test_charge_budget_stops_saturated_batch_splits_without_caching(monkeypatch, tmp_path):
    from decimal import Decimal

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(apify_workday, "MAX_REFRESH_CHARGE_USD", Decimal("0.02"))
    monkeypatch.setattr(apify_workday, "ITEM_LIMIT", 1)
    calls = []

    def fetch(aliases, days, timeout):
        calls.append(aliases)
        return [{"source": "workday"}]

    monkeypatch.setattr(apify_workday, "fetch", fetch)
    companies = [{"name": "One"}, {"name": "Two"}]
    status = {"One": {}, "Two": {}}
    cache = tmp_path / "apify.json"
    apify_workday.supplement(companies, dt.date.today().isoformat(), status,
                             {"One": [], "Two": []}, cache, lambda: 30)
    assert calls == [["One", "Two"]]
    assert all(source["apify_fallback"]["error"] == "charge_budget" for source in status.values())
    assert not cache.exists()
