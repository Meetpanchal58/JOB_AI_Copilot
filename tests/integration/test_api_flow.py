"""Full Auto Apply flow through the HTTP API against the Greenhouse mock (approve -> submit)."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from tests.conftest import job

pytestmark = pytest.mark.e2e


@pytest.fixture
async def client(env):
    from backend.main import app

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000",
                                     timeout=30) as c:
            c.headers["X-MRF-Token"] = (await c.get("/api/session")).json()["token"]
            yield c
    from backend.browser.manager import manager
    await manager.shutdown()


async def until(c, app_id, pred, timeout=60):
    for _ in range(int(timeout / 0.25)):
        a = (await c.get(f"/api/applications/{app_id}")).json()
        if pred(a):
            return a
        await asyncio.sleep(0.25)
    raise TimeoutError(a)


async def test_base_resume_upload_validates_before_replacing_and_preserves_profile(client, env):
    env.update_profile(preferences__reason_for_change="I want to do more analytics work.")
    url = "/api/profile/base-resume"
    base = (await client.get(url)).json()
    assert (await client.put(url, json={**base, "skills": []})).status_code == 422
    assert (await client.get(url)).json() == base
    valid = {**base, "headline": "Updated analyst headline"}
    assert (await client.put(url, json=valid)).status_code == 200
    assert (await client.get(url)).json() == valid
    assert (await client.get("/api/profile")).json()["preferences"]["reason_for_change"] == "I want to do more analytics work."


async def test_api_end_to_end(client, env, mock_portal):
    env.set_jobs([job("api-1", mock_portal.base + "/greenhouse/acme/jobs/123", source="greenhouse", req="API-1")])
    env.update_profile(compensation__expected_ctc_annual=1500000, work_authorization__authorized=True)
    jobs = (await client.get("/api/jobs")).json()
    assert jobs[0]["ats"] == "greenhouse" and jobs[0]["support"] == "full"
    app = (await client.post("/api/applications/start", json={"job_id": "api-1"})).json()
    a = await until(client, app["id"], lambda a: a["waiting"])
    assert a["needs"]["type"] == "missing_info"
    ref = a["needs"]["fields"][0]["ref"]
    assert (await client.post(f"/api/applications/{app['id']}/approve",
                              json={"snapshot_hash": "0" * 64})).status_code == 409
    r = await client.post(f"/api/applications/{app['id']}/answer", json={"answers": {ref: "Because of the team."},
                                                                         "remember": [ref]})
    assert r.status_code == 200
    a = await until(client, app["id"], lambda a: a["waiting"] and a["needs"]["type"] == "approval")
    review = (await client.get(f"/api/applications/{app['id']}/review")).json()
    assert review["resume"]["file_name"].endswith("_DA.pdf")
    assert (await client.get(f"/api/resumes/{review['resume']['id']}/file")).headers["content-type"] == "application/pdf"
    r = await client.post(f"/api/applications/{app['id']}/approve", json={"snapshot_hash": review["snapshot_hash"]})
    assert r.status_code == 400, "required declaration must be confirmed"
    r = await client.post(f"/api/applications/{app['id']}/submit", json={"token": "y" * 40})
    assert r.status_code == 403, "no approval, no submit"
    r = await client.post(f"/api/applications/{app['id']}/approve", json={
        "snapshot_hash": review["snapshot_hash"], "declarations_confirmed": [d["key"] for d in review["declarations"]]})
    token = r.json()["token"]
    r = await client.post(f"/api/applications/{app['id']}/submit", json={"token": token})
    assert r.status_code == 200
    a = await until(client, app["id"], lambda a: a["status"] in ("SUBMITTED", "SUBMISSION_UNVERIFIED", "FAILED"))
    assert a["status"] == "SUBMITTED"
    evs = (await client.get(f"/api/applications/{app['id']}/events/list")).json()
    steps = [e["step"] for e in evs]
    for s in ("job_available", "job_analyzed", "skills_tailored", "resume_generated", "browser_opened",
              "form_detected", "resume_uploaded", "waiting_approval", "submitted"):
        assert s in steps, s
    mem = (await client.get("/api/answer-memory")).json()
    assert any(m["answer"] == "Because of the team." for m in mem)
    r = await client.delete(f"/api/answer-memory/{mem[0]['id']}")
    assert r.status_code == 200
    r = await client.post("/api/applications/start", json={"job_id": "api-1"})
    assert r.status_code == 409, "duplicate prevented"
    r = await client.put(f"/api/applications/{app['id']}/outcome", json={"outcome": "INTERVIEW"})
    assert r.json()["outcome"] == "INTERVIEW"
