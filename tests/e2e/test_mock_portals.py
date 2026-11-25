"""End-to-end: real LangGraph workflow + Playwright (headless Chromium) against local mock ATS portals.

These prove workflow behaviour on mocks only. Mocks imitate public markup patterns of each platform; they
are not the real sites (see docs/ATS_COMPATIBILITY.md for live status).
"""
from __future__ import annotations

import httpx
import pytest

from backend.browser.manager import manager
from backend.database import repositories as repo
from backend.services.application_runner import ApplicationRunner, StartError
from tests.conftest import job
from tests.e2e.helpers import answer_all, approve, events, sign_in_workday, wait_pause

pytestmark = pytest.mark.e2e


def submissions(mock_portal) -> list[dict]:
    return httpx.get(mock_portal.base + "/_submissions").json()


@pytest.fixture
async def runner(env):
    r = ApplicationRunner()
    await r.startup()
    yield r
    await r.shutdown()
    await manager.shutdown()


async def test_greenhouse_full_flow_requires_approval(env, mock_portal, runner):
    env.set_jobs([job("gh-1", mock_portal.base + "/greenhouse/acme/jobs/123", source="greenhouse", req="GH-1")])
    env.update_profile(compensation__expected_ctc_annual=1200000, work_authorization__authorized=True)
    before = len(submissions(mock_portal))
    app = await runner.start("gh-1")
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "missing_info"
    assert [f["label"] for f in st["needs"]["fields"]] == ["Why do you want to join Acme?"]
    await runner.resume(app["id"], answer_all(st["needs"], {"Why do you want to join Acme?": "Analytics culture."}))
    st = await wait_pause(runner, app["id"])
    needs = st["needs"]
    assert needs["type"] == "approval" and repo.get_application(app["id"])["status"] == "READY_FOR_REVIEW"
    assert needs["resume"]["kind"] == "tailored"
    got = {a["label"]: a["value"] for a in needs["answers"]}
    assert got["First Name"] == "Asha" and got["Last Name"] == "Tester"
    assert got["Expected CTC (in LPA)"] == "12"
    assert got["Are you legally authorized to work in India?"] == "Yes"
    assert "Gender" not in got, "optional sensitive questions are never answered for you"
    assert needs["declarations"] and needs["declarations"][0]["required"]
    assert len(submissions(mock_portal)) == before, "nothing is submitted before approval"

    # A forged token is refused by the guard; nothing is submitted.
    await runner.resume(app["id"], {"action": "submit", "token": "forged-token-aaaaaaaaaaaaaaaaaaaa"})
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "approval"
    assert len(submissions(mock_portal)) == before

    # Approval without confirming the required declaration: refused.
    tok = approve(app["id"], st, declarations=[])
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "approval"
    assert any("declaration not confirmed" in w for w in st["needs"]["warnings"])
    assert len(submissions(mock_portal)) == before

    tok = approve(app["id"], st)
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    await wait_pause(runner, app["id"])
    a = repo.get_application(app["id"])
    assert a["status"] == "SUBMITTED" and a["confirmation_ref"]
    subs = submissions(mock_portal)
    assert len(subs) == before + 1 and subs[-1]["body"]["resume"] == 1
    # The same approval can't be used twice, and the job can't be started again.
    assert repo.consume_approval(tok) is False
    with pytest.raises(StartError) as e:
        await runner.start("gh-1")
    assert e.value.code == 409


async def test_lever_apply_entry_radio_and_bands(env, mock_portal, runner):
    env.set_jobs([job("lv-1", mock_portal.base + "/lever/acme/ba-1", title="Business Analyst", source="lever")])
    env.update_profile(preferences__work_mode="hybrid")
    app = await runner.start("lv-1")
    st = await wait_pause(runner, app["id"])
    if st["needs"]["type"] == "missing_info":
        await runner.resume(app["id"], answer_all(st["needs"], {"Are you willing to work hybrid from our Mumbai office?": "Yes"}))
        st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "approval", events(app["id"])
    got = {a["label"]: a["value"] for a in st["needs"]["answers"]}
    assert got["Full name"] == "Asha Tester"
    assert got["Total years of experience"] == "1-3 years", "2.5 verified years must not be rounded up to 3-5"
    assert got["Current company"] == "ShopCo"
    tok = approve(app["id"], st)
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    await wait_pause(runner, app["id"])
    assert repo.get_application(app["id"])["status"] == "SUBMITTED"


async def test_tailoring_failure_stops_before_portal(env, mock_portal, runner):
    opening = job("no-jd", mock_portal.base + "/greenhouse/acme/jobs/123", source="greenhouse")
    env.set_jobs([{**opening, "descriptionText": ""}])
    app = await runner.start("no-jd")
    st = await wait_pause(runner, app["id"])
    assert repo.get_application(app["id"])["status"] == "FAILED"
    assert not st.get("browser_session_id")
    assert "Choose Original explicitly" in st["error"]


async def test_workday_multipage_login_sections_conditional_declaration(env, mock_portal, runner):
    env.set_jobs([job("wd-1", mock_portal.base + "/workday/en-US/careers/job/Mumbai/Data-Scientist_R-1",
                      title="Data Scientist", source="workday", req="R-1")])
    env.update_profile(compensation__current_ctc_annual=900000, preferences__notice_period_days=60,
                       preferences__open_to_relocation=True, preferences__preferred_locations=["Mumbai", "Pune"],
                       preferences__how_did_you_hear="Company Website")
    before = len(submissions(mock_portal))
    app = await runner.start("wd-1")
    seen = []
    for _ in range(10):
        st = await wait_pause(runner, app["id"])
        t = (st.get("needs") or {}).get("type")
        seen.append(t)
        if t == "login":
            assert repo.get_application(app["id"])["status"] == "WAITING_FOR_LOGIN"
            await sign_in_workday(st)
            await runner.resume(app["id"], {"action": "continue"})
        elif t == "missing_info":
            assert len(submissions(mock_portal)) == before
            await runner.resume(app["id"], answer_all(st["needs"]))
        elif t == "approval":
            break
        else:
            pytest.fail(f"unexpected pause {t}: {events(app['id'])[-5:]}")
    assert seen[0] == "login"
    assert "missing_info" in seen, "the terms declaration on an inner page needs your confirmation"
    got = {}
    for a in st["needs"]["answers"]:
        got.setdefault(a["label"], []).append(a["value"])
    assert got["Job Title"] == ["Data Analyst"] and got["Company"] == ["ShopCo"]
    assert got["I currently work here"] == ["Yes"] and got["Month"] == ["05"] and got["Year"] == ["2024"]
    assert sorted(got["School or University"]) == ["Test College, Mumbai University", "Test University"]
    assert got["Which city would you prefer?"] == ["Mumbai, Pune"], "conditional question was answered"
    assert got["What is your notice period?"] == ["60 days"]
    assert len(submissions(mock_portal)) == before
    tok = approve(app["id"], st)
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    await wait_pause(runner, app["id"])
    a = repo.get_application(app["id"])
    assert a["status"] == "SUBMITTED" and a["confirmation_ref"].startswith("REF-")
    body = submissions(mock_portal)[-1]["body"]
    assert body["agreementCheckbox"] == "on" and body["file-upload-input-ref"].endswith("_DS.pdf")
    assert body["prefCity"] == "Mumbai, Pune"


async def test_captcha_pauses_then_cancel(env, mock_portal, runner):
    env.set_jobs([job("cap-1", mock_portal.base + "/captcha/job/1")])
    before = len(submissions(mock_portal))
    app = await runner.start("cap-1")
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "captcha"
    await runner.cancel(app["id"])
    await wait_pause(runner, app["id"])
    assert repo.get_application(app["id"])["status"] == "CANCELLED"
    assert len(submissions(mock_portal)) == before
    # Cancelling releases the duplicate slot: the job can be started again later.
    app2 = await runner.start("cap-1")
    await wait_pause(runner, app2["id"])
    await runner.cancel(app2["id"])
    await wait_pause(runner, app2["id"])


async def test_closed_job(env, mock_portal, runner):
    env.set_jobs([job("cl-1", mock_portal.base + "/closed/job/1")])
    app = await runner.start("cl-1")
    await wait_pause(runner, app["id"])
    assert repo.get_application(app["id"])["status"] == "JOB_CLOSED"


async def test_unknown_page_switches_to_assisted_mode(env, mock_portal, runner):
    env.set_jobs([job("gen-1", mock_portal.base + "/generic/job/1")])
    app = await runner.start("gen-1")
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "assist", events(app["id"])
    filled = {a["label"]: a["value"] for a in st["all_answers"].values() if a.get("value")}
    assert filled.get("First name") == "Asha"
    page = manager.page(st["browser_session_id"])
    await page.set_content("<h1>Application submitted</h1><p>Reference number: REF-MANUAL</p>")
    await runner.resume(app["id"], {"action": "verify_manual_submission"})
    await wait_pause(runner, app["id"])
    tracking = repo.get_application(app["id"])
    assert tracking["status"] == "SUBMITTED" and tracking["outcome"] == "APPLIED"
    assert tracking["confirmation_ref"] == "REF-MANUAL"


async def test_no_false_confirmation(env, mock_portal, runner):
    env.set_jobs([job("sil-1", mock_portal.base + "/silent/acme/jobs/9", source="greenhouse")])
    env.update_profile(compensation__expected_ctc_annual=1200000, work_authorization__authorized=True)
    app = await runner.start("sil-1")
    st = await wait_pause(runner, app["id"])
    await runner.resume(app["id"], answer_all(st["needs"]))
    st = await wait_pause(runner, app["id"])
    tok = approve(app["id"], st)
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    await wait_pause(runner, app["id"])
    a = repo.get_application(app["id"])
    assert a["status"] == "SUBMISSION_UNVERIFIED", "a click without a confirmation is never reported as success"


async def test_change_after_approval_invalidates(env, mock_portal, runner):
    env.set_jobs([job("gh-2", mock_portal.base + "/greenhouse/acme/jobs/123", source="greenhouse", req="GH-2")])
    env.update_profile(compensation__expected_ctc_annual=1200000, work_authorization__authorized=True)
    before = len(submissions(mock_portal))
    app = await runner.start("gh-2")
    st = await wait_pause(runner, app["id"])
    await runner.resume(app["id"], answer_all(st["needs"]))
    st = await wait_pause(runner, app["id"])
    tok = approve(app["id"], st)
    pg = manager.page(st["browser_session_id"])
    await pg.fill("#ectc", "99")  # something changes on the page after you approved
    await runner.resume(app["id"], {"action": "submit", "token": tok})
    st = await wait_pause(runner, app["id"])
    assert st["needs"]["type"] == "approval"
    assert any("changed" in w for w in st["needs"]["warnings"])
    assert repo.get_approval(tok)["invalidated_at"] is not None
    assert len(submissions(mock_portal)) == before
    await runner.cancel(app["id"])
    await wait_pause(runner, app["id"])


async def test_checkpoint_recovery_after_restart(env, mock_portal):
    env.set_jobs([job("gh-3", mock_portal.base + "/greenhouse/acme/jobs/123", source="greenhouse", req="GH-3")])
    env.update_profile(compensation__expected_ctc_annual=1200000, work_authorization__authorized=True)
    r1 = ApplicationRunner()
    await r1.startup()
    app = await r1.start("gh-3")
    st = await wait_pause(r1, app["id"])
    assert st["needs"]["type"] == "missing_info"
    await r1.shutdown()
    await manager.shutdown()  # simulate the app (and its browser) stopping

    r2 = ApplicationRunner()
    await r2.startup()
    try:
        st = await r2.state(app["id"])
        assert st["_waiting"] and st["needs"]["type"] == "missing_info", "paused workflow survives a restart"
        await r2.resume(app["id"], answer_all(st["needs"]))
        st = await wait_pause(r2, app["id"])
        # The browser page was gone: the workflow re-opened the portal and asks again on the fresh page,
        # or reaches review if the remembered answer matched by question.
        assert st["needs"]["type"] in ("approval", "missing_info")
        if st["needs"]["type"] == "missing_info":
            await r2.resume(app["id"], answer_all(st["needs"]))
            st = await wait_pause(r2, app["id"])
        assert st["needs"]["type"] == "approval"
        assert any("reopening" in m or "Browser opened" in m for m in events(app["id"]))
        await r2.cancel(app["id"])
        await wait_pause(r2, app["id"])
    finally:
        await r2.shutdown()
        await manager.shutdown()
