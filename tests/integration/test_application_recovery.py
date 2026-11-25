from __future__ import annotations

from unittest.mock import AsyncMock

from backend.database import repositories as repo
from backend.database.models import WorkflowStatus
from backend.services.application_runner import ApplicationRunner


async def test_restart_does_not_resume_interrupted_submission(env, monkeypatch):
    url = "https://jobs.lever.co/acme/example"
    app = repo.create_application(
        job_id="example", company="Acme", company_key="acme", title="Analyst",
        apply_url=url, canonical_url=url, dedupe_key="acme-example", thread_id="app-example",
        status=WorkflowStatus.SUBMITTING,
    )
    token = "approval-test-token"
    repo.create_approval(app["id"], token, "snapshot-hash", {}, [])

    runner = ApplicationRunner()
    state = AsyncMock(return_value={"_next": ["submit"], "_waiting": False})
    monkeypatch.setattr(runner, "state", state)

    assert await runner.recover() == []
    state.assert_not_awaited()
    assert repo.get_application(app["id"])["status"] == WorkflowStatus.SUBMISSION_UNVERIFIED.value
    assert repo.get_approval(token)["invalidated_at"] is not None
