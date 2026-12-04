"""Automatic JD review budget, cache and failure handling in the cloud refresh job."""
import io
import json
from urllib.error import HTTPError

import pytest

pytest.importorskip("google.cloud.storage")
from google.api_core.exceptions import PreconditionFailed  # noqa: E402
from tools import refresh_cloud_feed as refresh  # noqa: E402

JD = ("You will build dashboards in Tableau for the pricing team.\n"
      "Write SQL queries against Snowflake to analyse promotions.\n")


class Blob:
    def __init__(self, store, name):
        self.store, self.name = store, name

    @property
    def generation(self):
        return self.store.get(self.name, (None, 0))[1]

    def download_as_text(self, if_generation_match=None):
        data, generation = self.store[self.name]
        assert if_generation_match in (None, generation)
        return data

    def upload_from_string(self, data, content_type=None, if_generation_match=None):
        current = self.store.get(self.name, (None, 0))[1]
        if if_generation_match is not None and if_generation_match != current:
            raise PreconditionFailed("precondition failed")
        self.store[self.name] = (data, current + 1)

    def upload_from_filename(self, path, content_type=None, if_generation_match=None):
        self.upload_from_string(open(path, encoding="utf-8").read(), content_type, if_generation_match)

    def download_to_filename(self, path, if_generation_match=None):
        open(path, "w", encoding="utf-8").write(self.download_as_text(if_generation_match))


class Bucket:
    name = "test-bucket"

    def __init__(self):
        self.store = {}

    def get_blob(self, name):
        return Blob(self.store, name) if name in self.store else None

    def blob(self, name):
        return Blob(self.store, name)


def completion(role="DA", evidence=("You will build dashboards in Tableau for the pricing team.",)):
    return {"choices": [{"message": {"content": json.dumps({"role": role, "evidence": list(evidence)})}}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 60}}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("JD_LLM_MODEL", "test-model")
    monkeypatch.setenv("JD_MONTHLY_BUDGET_USD", "5")
    monkeypatch.setenv("JD_INPUT_USD_PER_MILLION", "0.4")
    monkeypatch.setenv("JD_OUTPUT_USD_PER_MILLION", "1.6")


def jobs(n=1, title="Data Analyst"):
    return [{"id": str(i), "title": title, "descriptionText": JD} for i in range(n)]


def test_disabled_review_explains_missing_configuration(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("JD_LLM_MODEL", "m")
    result = refresh.automatic_review(Bucket(), jobs())
    assert result["enabled"] is False and "OPENAI_API_KEY" in result["note"]


def test_review_is_cached_and_reconciled_to_actual_usage(configured, monkeypatch):
    calls = []
    monkeypatch.setattr(refresh, "_chat_completion", lambda key, payload: calls.append(payload) or completion())
    bucket = Bucket()
    first = refresh.automatic_review(bucket, jobs(2))
    assert first["reviewed"] == 1 and first["cached"] == 1 and len(calls) == 1
    assert first["reserved_usd"] == "0.000256"  # 400*0.4/1e6 + 60*1.6/1e6
    again = jobs(1)
    second = refresh.automatic_review(bucket, again)
    assert second["calls"] == 0 and again[0]["semantic_analysis"]["role"] == "DA"


def test_budget_blocks_requests_before_they_are_sent(configured, monkeypatch):
    monkeypatch.setenv("JD_MONTHLY_BUDGET_USD", "0.000001")
    monkeypatch.setattr(refresh, "_chat_completion", lambda *a: pytest.fail("no paid request expected"))
    result = refresh.automatic_review(Bucket(), jobs())
    assert result["calls"] == 0 and result["budget_skipped"] == 1


def test_unverifiable_evidence_is_rejected_and_review_continues(configured, monkeypatch):
    outputs = iter([completion(evidence=("Text that is not in the description at all.",)), completion()])
    monkeypatch.setattr(refresh, "_chat_completion", lambda *a: next(outputs))
    result = refresh.automatic_review(Bucket(), jobs(1, "A") + jobs(1, "B"))
    assert result["invalid"] == 1 and result["reviewed"] == 1


def test_empty_model_output_does_not_stop_other_reviews(configured, monkeypatch):
    outputs = iter([{"choices": [{"message": {"content": ""}}]}, completion()])
    monkeypatch.setattr(refresh, "_chat_completion", lambda *a: next(outputs))
    result = refresh.automatic_review(Bucket(), jobs(1, "A") + jobs(1, "B"))
    assert result["invalid"] == 1 and result["reviewed"] == 1 and result["stopped"] is None


def test_api_error_releases_reservation_and_stops(configured, monkeypatch):
    def fail(*args):
        raise HTTPError("https://api.openai.com", 401, "unauthorized", {}, io.BytesIO(b""))

    monkeypatch.setattr(refresh, "_chat_completion", fail)
    bucket = Bucket()
    result = refresh.automatic_review(bucket, jobs(1, "A") + jobs(1, "B"))
    assert result["stopped"] == "HTTP 401" and result["calls"] == 1
    state = json.loads(bucket.store["jd-analysis-cache.json"][0])
    assert float(state["reserved_usd"][next(iter(state["reserved_usd"]))]) == 0
    assert result["monthly_reserved_calls"] == 0


def test_chat_completion_retries_rate_limit(monkeypatch):
    attempts = []

    class Ok(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout):
        attempts.append(1)
        if len(attempts) == 1:
            raise HTTPError(request.full_url, 429, "slow down", {}, io.BytesIO(b""))
        return Ok(json.dumps(completion()).encode())

    monkeypatch.setattr(refresh.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(refresh.time, "sleep", lambda s: None)
    assert refresh._chat_completion("k", {})["choices"]
    assert len(attempts) == 2


def fake_collector(monkeypatch, statuses, roles):
    def run(cmd, stdout, check):
        status_path = cmd[cmd.index("--status") + 1]
        json.dump(statuses, open(status_path, "w"))
        for role in roles:
            stdout.write(json.dumps(role) + "\n")

    monkeypatch.setattr(refresh.subprocess, "run", run)


def test_refresh_publishes_honest_coverage(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    statuses = {
        "NIQ": {"type": "smartrecruiters", "listed": 85, "in_cities": 51, "kept": 1, "error": None},
        "Visa": {"type": "smartrecruiters", "listed": 0, "in_cities": 0, "kept": 0, "error": None},
        "P&G": {"type": "workday", "listed": 27, "in_cities": 17, "kept": 0, "error": "blocked: HTTP 429"},
        "Jio": {"type": "none", "listed": 0, "in_cities": 0, "kept": 0, "error": "no portal"},
    }
    role = {"company": "NIQ", "title": "Data Analyst", "location": "Mumbai", "reqId": "1", "applyLink": "https://x/1", "postedDate": "2026-11-25",
            "descriptionText": JD}
    fake_collector(monkeypatch, statuses, [role])
    bucket = Bucket()
    refresh.refresh(bucket, days=7)
    meta = json.loads(bucket.store["meta.json"][0])
    assert meta["coverage"]["successful"] == 1 and meta["coverage"]["configured"] == 3
    assert meta["coverage"]["empty"] == 1 and meta["coverage"]["partial"] == 1 and meta["coverage"]["unconfigured"] == 1
    assert meta["sources"]["Visa"]["state"] == "empty"
    assert "OPENAI_API_KEY" in meta["semantic_review"]["note"]
    assert json.loads(bucket.store["jobs.json"][0])[0]["title"] == "Data Analyst"


def test_refresh_passes_previous_source_durations_to_the_collector(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    previous = {"Acme": {"state": "ok", "seconds": 30.5}}
    bucket.blob("meta.json").upload_from_string(json.dumps({"sources": previous}))

    def run(command, stdout, check):
        from pathlib import Path

        prior_path = Path(command[command.index("--previous") + 1])
        hints = json.loads(prior_path.read_text())
        assert hints["Acme"]["state"] == "ok" and hints["Acme"]["seconds"] == 30.5
        assert hints["Acme"]["blocked_streak"] == 0
        status_path = Path(command[command.index("--status") + 1])
        current = {"Acme": {"type": "workday", "state": "ok", "listed": 1, "kept": 0}}
        status_path.write_text(json.dumps(current))

    monkeypatch.setattr(refresh.subprocess, "run", run)
    refresh.refresh(bucket, days=7)
    assert "collect " in capsys.readouterr().out


def test_refresh_keeps_feed_when_nothing_was_collected(monkeypatch):
    statuses = {"Visa": {"type": "smartrecruiters", "listed": 0, "in_cities": 0, "kept": 0, "error": None},
                "P&G": {"type": "workday", "listed": 0, "in_cities": 0, "kept": 0, "error": "blocked: HTTP 429"}}
    fake_collector(monkeypatch, statuses, [])
    bucket = Bucket()
    with pytest.raises(RuntimeError, match="kept"):
        refresh.refresh(bucket, days=7)
    assert "meta.json" not in bucket.store


def test_evidence_with_different_spacing_is_stored_as_the_exact_jd_text(configured, monkeypatch):
    jd = "You will build dashboards in  Tableau\nfor the pricing team – weekly.\n"
    model_quote = "You will build dashboards in Tableau for the pricing team - weekly."
    monkeypatch.setattr(refresh, "_chat_completion", lambda *a: completion(evidence=(model_quote,)))
    job = {"id": "1", "title": "Data Analyst", "descriptionText": jd}
    result = refresh.automatic_review(Bucket(), [job])
    assert result["reviewed"] == 1 and result["invalid"] == 0
    stored = job["semantic_analysis"]["evidence"][0]
    assert stored == "You will build dashboards in  Tableau\nfor the pricing team – weekly." and stored in jd


def test_verbatim_excerpt_requires_the_same_words():
    jd = "Own the weekly revenue forecast.\nPartner with “growth” marketing."
    assert refresh.verbatim_excerpt('Partner with "growth" marketing.', jd) == "Partner with “growth” marketing."
    assert refresh.verbatim_excerpt("Own the monthly revenue forecast.", jd) is None
    assert refresh.verbatim_excerpt("own the weekly revenue forecast.", jd) is None
    assert refresh.verbatim_excerpt("   ", jd) is None


def test_refresh_merges_into_a_feed_published_during_collection(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    bucket.blob("jobs.json").upload_from_string('[{"id":"initial"}]')
    newer = [{"id": "newer", "company": "Other", "reqId": "9", "title": "Analyst", "location": "Mumbai", "status": "open"}]
    role = {"company": "Acme", "title": "Data Analyst", "location": "Mumbai", "reqId": "1", "applyLink": "https://x/1",
            "postedDate": "2026-11-25", "descriptionText": JD}
    fake_collector(monkeypatch, {"Acme": {"type": "lever", "listed": 1, "kept": 1, "error": None}}, [role])
    run = refresh.subprocess.run

    def concurrent_refresh(*args, **kwargs):
        run(*args, **kwargs)
        bucket.blob("jobs.json").upload_from_string(json.dumps(newer), if_generation_match=1)

    monkeypatch.setattr(refresh.subprocess, "run", concurrent_refresh)
    refresh.refresh(bucket, days=7)
    data, generation = bucket.store["jobs.json"]
    assert generation == 3
    assert {job["id"] for job in json.loads(data)} == {"newer", "acme_1"}
    assert "meta.json" in bucket.store


def test_refresh_gives_up_when_the_feed_keeps_changing(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    bucket.blob("jobs.json").upload_from_string("[]")
    fake_collector(monkeypatch, {"Acme": {"type": "lever", "listed": 1, "kept": 0, "error": None}}, [])

    def always_conflict(*args, **kwargs):
        bucket.blob("jobs.json").upload_from_string("[]")
        raise PreconditionFailed("changed again")

    monkeypatch.setattr(refresh, "_merge_and_publish", always_conflict)
    with pytest.raises(PreconditionFailed):
        refresh.refresh(bucket, days=7)


def test_known_details_reuse_only_recent_open_records(tmp_path):
    import datetime as dt

    now = dt.datetime(2026, 11, 29, 9, 0, tzinfo=dt.timezone.utc)
    recent, stale = "2026-11-29T01:00:00+00:00", "2026-11-27T01:00:00+00:00"
    jobs = [
        {"company": "Acme", "reqId": "R1", "descriptionText": "JD", "postedDate": "2026-11-25", "detailCheckedAt": recent},
        {"company": "Acme", "reqId": "R2", "descriptionText": "JD", "detailCheckedAt": stale},
        {"company": "Acme", "reqId": "R3", "descriptionText": "JD", "detailCheckedAt": recent, "status": "closed"},
        {"company": "Acme", "reqId": "R4", "descriptionText": "JD", "detailCheckedAt": recent, "detailPending": True},
        {"company": "Acme", "reqId": "R5", "descriptionText": "", "detailCheckedAt": recent},
        {"company": "Acme", "reqId": "R6", "descriptionText": "JD"},
    ]
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps(jobs))
    known = refresh.known_details(path, now=now, hours=24)
    assert list(known) == ["acme|r1"]
    assert known["acme|r1"]["postedDate"] == "2026-11-25"
    assert refresh.known_details(tmp_path / "missing.json") == {}


def test_refresh_passes_known_details_to_the_collector(monkeypatch):
    import datetime as dt

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    checked = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    bucket.blob("jobs.json").upload_from_string(json.dumps([
        {"id": "acme_r1", "company": "Acme", "reqId": "R1", "descriptionText": JD, "detailCheckedAt": checked}]))
    seen = {}

    def run(command, stdout, check):
        from pathlib import Path

        seen.update(json.loads(Path(command[command.index("--known") + 1]).read_text()))
        Path(command[command.index("--status") + 1]).write_text(json.dumps(
            {"Acme": {"type": "lever", "listed": 1, "kept": 0, "error": None}}))

    monkeypatch.setattr(refresh.subprocess, "run", run)
    refresh.refresh(bucket, days=7)
    assert seen["acme|r1"]["descriptionText"] == JD


def test_review_stops_starting_calls_after_its_time_budget(configured, monkeypatch):
    monkeypatch.setattr(refresh, "_chat_completion", lambda key, payload: pytest.fail("no call after the budget"))
    jobs = [{"title": "Analyst", "descriptionText": JD}]
    result = refresh.automatic_review(Bucket(), jobs, seconds=-1)
    assert result["calls"] == 0 and "time budget" in result["stopped"]


def test_refresh_applies_only_explicit_closures_from_successful_sources(monkeypatch):
    bucket = Bucket()
    jobs = [
        {"id": "acme_1", "company": "Acme", "reqId": "1", "applyLink": "https://example.com/1", "location": "Mumbai"},
        {"id": "beta_2", "company": "Beta", "reqId": "2", "applyLink": "https://example.com/2", "location": "Thane"},
    ]
    bucket.blob("jobs.json").upload_from_string(json.dumps(jobs))
    statuses = {
        job["company"]: {
            "type": "workday", "listed": 2, "kept": 0, "state": state,
            "closures": [{"reqId": job["reqId"], "applyLink": job["applyLink"], "reason": "official detail HTTP 410"}],
        }
        for job, state in zip(jobs, ("ok", "partial"))
    }
    fake_collector(monkeypatch, statuses, [])
    refresh.refresh(bucket, days=7)
    entries = {job["id"]: job for job in json.loads(bucket.store["jobs.json"][0])}
    assert entries["acme_1"]["status"] == "closed"
    assert "status" not in entries["beta_2"]
    assert "closures" not in json.loads(bucket.store["meta.json"][0])["sources"]["Acme"]

    updated = {**jobs[0], "title": "Business Analyst", "descriptionText": JD}
    fake_collector(monkeypatch, {"Acme": {"type": "workday", "listed": 1, "kept": 1, "error": None}}, [updated])
    refresh.refresh(bucket, days=7)
    entries = {job["id"]: job for job in json.loads(bucket.store["jobs.json"][0])}
    assert entries["acme_1"]["status"] == "open"
    assert "collectorClosure" not in entries["acme_1"]


def test_blocked_streaks_count_consecutive_runs_and_carry_forward(monkeypatch):
    monkeypatch.setattr(refresh, "retired_source_names", lambda: {"retired"})
    published = {"Tenant": {"state": "blocked", "blocked_streak": 1}, "Quiet": {"state": "ok", "checked_at": "t"},
                 "Retired": {"state": "ok"},
                 "Recovered": {"state": "blocked", "blocked_streak": 3}}
    sources = {"Tenant": {"state": "blocked"}, "Recovered": {"state": "ok"}}
    refresh._track_streaks(sources, published)
    assert sources["Tenant"]["blocked_streak"] == 2 and sources["Recovered"]["blocked_streak"] == 0
    refresh._carry_forward(sources, published)
    assert "Retired" not in sources
    assert sources["Quiet"] == {"state": "ok", "checked_at": "t"}
    assert sources["Tenant"]["state"] == "blocked"  # this run's result wins over the published one


def test_previous_sources_expose_hints_for_quick_selection():
    hints = refresh._previous_sources(None, {"A": {"state": "blocked", "seconds": 4, "checked_at": "t"},
                                             "B": {"state": "ok", "blocked_streak": 0}})
    assert hints["A"]["blocked_streak"] == 1 and hints["B"]["blocked_streak"] == 0
    assert hints["A"]["checked_at"] == "t"


def test_refresh_carries_the_robots_cache_between_runs(monkeypatch):
    from pathlib import Path
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    bucket.blob("robots-cache.json").upload_from_string('{"https://a.example": {"body": "", "fetched_at": "x"}}')

    def run(command, stdout, check):
        path = Path(command[command.index("--robots-cache") + 1])
        assert "https://a.example" in json.loads(path.read_text())
        path.write_text('{"https://b.example": {"body": "", "fetched_at": "y"}}')
        Path(command[command.index("--status") + 1]).write_text(json.dumps(
            {"Acme": {"type": "workday", "state": "ok", "listed": 1, "kept": 0}}))

    monkeypatch.setattr(refresh.subprocess, "run", run)
    refresh.refresh(bucket, days=7)
    assert "https://b.example" in json.loads(bucket.store["robots-cache.json"][0])


def test_deferred_source_keeps_its_last_published_record():
    published = {"Axis": {"type": "zwayam", "state": "ok", "listed": 712, "kept": 25,
                          "checked_at": "2026-11-29T02:00:00+00:00"}}
    sources = {"Axis": {"type": "zwayam", "listed": 0, "kept": 0, "deferred": True, "error": "skipped: full list"},
               "New": {"type": "zwayam", "listed": 0, "kept": 0, "deferred": True, "error": "skipped: full list"}}
    refresh._keep_deferred(sources, published)
    assert sources["Axis"]["state"] == "ok" and sources["Axis"]["checked_at"] == "2026-11-29T02:00:00+00:00"
    assert sources["Axis"]["deferred"] and "state" not in sources["New"]
    hints = refresh._previous_sources(None, {"Axis": {**published["Axis"], "listing_dated": False}})
    assert hints["Axis"]["listing_dated"] is False


def test_refresh_lease_blocks_other_modes_and_releases_on_failure(monkeypatch):
    bucket = Bucket()
    attempts = []

    def execute(bucket, days, workers, mode):
        attempts.append(mode)
        refresh.refresh(bucket, days, workers, "quick")
        raise RuntimeError("collection failure")

    monkeypatch.setattr(refresh, "_refresh_feed", execute)
    with pytest.raises(RuntimeError, match="collection failure"):
        refresh.refresh(bucket, 7)
    assert attempts == ["full"]
    assert json.loads(bucket.store[refresh.REFRESH_LEASE_BLOB][0]) == {"expires_at": 0}


def test_refresh_passes_persisted_rate_state_to_collector(monkeypatch):
    bucket = Bucket()
    bucket.store[refresh.RATE_STATE_BLOB] = ('{"host":{"until":1000}}', 2)

    def run(cmd, stdout, check):
        with open(cmd[cmd.index("--rate-state") + 1], "r+", encoding="utf-8") as f:
            assert json.load(f) == {"host": {"until": 1000}}
            f.seek(0)
            f.truncate()
            json.dump({"host": {"until": 2000}}, f)
        raise RuntimeError("collector stopped")

    monkeypatch.setattr(refresh.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="collector stopped"):
        refresh.refresh(bucket, 7)
    data, generation = bucket.store[refresh.RATE_STATE_BLOB]
    assert json.loads(data) == {"host": {"until": 2000}}
    assert generation == 3


def test_refresh_shares_apify_cache_between_full_and_quick_runs(monkeypatch):
    from pathlib import Path

    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    bucket = Bucket()
    cache_reads = []

    def run(command, stdout, check):
        cache = Path(command[command.index("--apify-cache") + 1])
        cache_reads.append(json.loads(cache.read_text()) if cache.exists() else None)
        cache.write_text(json.dumps({"company": {"at": 123, "rows": []}}))
        Path(command[command.index("--status") + 1]).write_text(json.dumps({
            "Employer": {"type": "workday", "state": "blocked", "listed": 0, "kept": 0,
                         "in_cities": 0, "error": "blocked: challenge",
                         "apify_fallback": {"accepted": 1}},
        }))
        stdout.write(json.dumps({"company": "Employer", "reqId": "R-123", "location": "Mumbai",
                                 "detailPending": True, "listingProvenance": "apify"}))

    monkeypatch.setattr(refresh.subprocess, "run", run)
    refresh.refresh(bucket, days=7, mode="full")
    refresh.refresh(bucket, days=7, mode="quick")
    expected = {"company": {"at": 123, "rows": []}}
    assert cache_reads == [None, expected]
    assert json.loads(bucket.store[refresh.APIFY_CACHE_BLOB][0]) == expected
    assert json.loads(bucket.store["meta.json"][0])["sources"]["Employer"]["state"] == "blocked"
    assert json.loads(bucket.store["jobs.json"][0])[0]["listingProvenance"] == "apify"


def test_refresh_applies_audit_to_retained_rows_without_overwriting_newer_details(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bucket = Bucket()
    jobs = [{"id": f"acme_{i}", "company": "Acme", "reqId": str(i), "status": "open",
             "applyLink": f"https://jobs.example.test/{i}", "location": "Mumbai",
             "detailPending": True, "liveStatusUnverified": True}
            for i in range(4)]
    bucket.blob("jobs.json").upload_from_string(json.dumps(jobs))
    statuses = {"Acme": {"type": "workday", "listed": 1, "kept": 1, "state": "ok"}}
    fresh = {**jobs[3], "descriptionText": "Current description", "detailPending": False,
             "detailCheckedAt": "2026-12-04T12:30:00+00:00"}
    fake_collector(monkeypatch, statuses, [fresh])
    run = refresh.subprocess.run

    def collector_with_audit(cmd, **kwargs):
        run(cmd, **kwargs)
        audit_path = cmd[cmd.index("--audit-results") + 1]
        updates = [{"id": j["id"], "applyLink": j["applyLink"], "detailAuditAt": "2026-12-04T12:00:00+00:00"}
                   for j in jobs]
        updates[0].update(detail={"descriptionText": JD, "postedDate": "2026-12-02"}, verifiedLocation=True)
        updates[1]["reason"] = "official detail HTTP 410"
        updates[3]["reason"] = "stale closure"
        with open(audit_path, "w") as output:
            json.dump(updates, output)

    monkeypatch.setattr(refresh.subprocess, "run", collector_with_audit)
    refresh.refresh(bucket, days=7)
    feed = {job["id"]: job for job in json.loads(bucket.store["jobs.json"][0])}
    assert feed["acme_0"]["descriptionText"] == JD
    assert "detailPending" not in feed["acme_0"]
    assert "liveStatusUnverified" not in feed["acme_0"]
    assert feed["acme_1"]["status"] == "closed"
    assert feed["acme_2"]["status"] == "open" and feed["acme_2"]["detailPending"]
    assert feed["acme_3"]["status"] == "open" and feed["acme_3"]["descriptionText"] == "Current description"
    assert json.loads(bucket.store["meta.json"][0])["newCount"] == 0
