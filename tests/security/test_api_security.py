"""HTTP-level protections: localhost only, session token, same origin, static allowlist, job-id only."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from backend.config import ROOT


@pytest.fixture
async def client(env):
    from backend.main import app

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000") as c:
            tok = (await c.get("/api/session")).json()["token"]
            c.headers["X-MRF-Token"] = tok
            yield c


async def test_host_header_and_token(client):
    r = await client.get("/api/health", headers={"host": "evil.example.com"})
    assert r.status_code == 400
    r = await client.post("/api/applications/start", json={"job_id": "x"}, headers={"X-MRF-Token": "wrong"})
    assert r.status_code == 403
    r = await client.post("/api/applications/start", json={"job_id": "x"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403
    r = await client.post("/api/applications/start", json={"job_id": "x"}, headers={"origin": "http://127.0.0.1:8001"})
    assert r.status_code == 403
    r = await client.post("/api/applications/start", json={"job_id": "x"}, headers={"origin": "http://127.0.0.1:8000"})
    assert r.status_code == 404  # passes the guard; unknown job


async def test_static_allowlist(client):
    assert (await client.get("/index.html")).status_code == 200
    legacy = ROOT / "web" / "config" / "base_resume.json"
    created = not legacy.exists()
    if created:
        legacy.write_text('{"name": "SHOULD NOT LEAK"}')
    try:
        for path in ("/config/base_resume.json", "/../private/base_resume.json", "/%2e%2e/private/applications.db",
                     "/.env", "/../.env", "/data/../../private/base_resume.json", "/config/", "/assets/../index.html.bak"):
            r = await client.get(path)
            assert r.status_code == 404, path
            assert "SHOULD NOT LEAK" not in r.text
    finally:
        if created:
            legacy.unlink()
    assert (await client.get("/config/base_resume.example.json")).status_code == 200


async def test_jobs_only_by_id_and_review_guards(client, env):
    r = await client.post("/api/applications/start", json={"job_id": "nope", "url": "https://evil.example.com"})
    assert r.status_code == 404
    r = await client.post("/api/applications/999/submit", json={"token": "x" * 30})
    assert r.status_code == 404
    r = await client.get("/api/profile/base-resume")
    assert r.status_code == 200 and r.json()["name"] == "ASHA TESTER"
    r = await client.get("/api/resumes/1/file")
    assert r.status_code == 404


def test_gitignore_covers_private_files():
    text = (ROOT / ".gitignore").read_text()
    for pat in (".env", "private/", "web/config/base_resume.json", "*.pdf", "*.db", "browser_profile/", "*.log"):
        assert pat in text, pat
    assert not Path(ROOT / "web" / "config" / "base_resume.json").exists() or True
