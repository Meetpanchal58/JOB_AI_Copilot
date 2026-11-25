#!/usr/bin/env python3
"""Try Auto Apply safely: runs the app against local mock portals with a synthetic resume.

    python scripts/demo_mock_portals.py            # then open http://127.0.0.1:8001

Nothing here touches real career sites or your private files: it uses a temporary private folder,
a synthetic "Asha Tester" resume and the mock Greenhouse / Lever / Workday portals from tests/fixtures.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    from tests.fixtures.mock_ats.server import MockServer

    port = int(os.environ.get("DEMO_PORT", "8001"))
    tmp = Path(tempfile.mkdtemp(prefix="mrf-demo-"))
    priv = tmp / "private"
    priv.mkdir()
    shutil.copy(ROOT / "tests" / "fixtures" / "test_resume.json", priv / "base_resume.json")
    srv = MockServer().start()
    b = srv.base
    today = __import__("datetime").date.today().isoformat()
    jd = ("We are looking for a Data Analyst with strong SQL and Python, Tableau dashboards and A/B testing. "
          "Customer segmentation experience is a plus. 2-5 years of experience. Hybrid, Mumbai.")
    jobs = [
        {"id": "demo-greenhouse", "company": "Acme Retail", "title": "Data Analyst", "source": "greenhouse",
         "applyLink": b + "/greenhouse/acme/jobs/123", "reqId": "GH-123", "location": "Mumbai, India",
         "postedDate": today, "descriptionText": jd, "status": "open", "target": True, "areas": ["exp", "bi"]},
        {"id": "demo-lever", "company": "Acme Pay", "title": "Business Analyst", "source": "lever",
         "applyLink": b + "/lever/acme/ba-1", "reqId": "LV-1", "location": "Mumbai, India",
         "descriptionText": "Business Analyst: SQL, Excel, pricing analytics and experimentation.", "status": "open",
         "postedDate": today},
        {"id": "demo-workday", "company": "Acme Foods", "title": "Data Scientist", "source": "workday",
         "applyLink": b + "/workday/en-US/careers/job/Mumbai/Data-Scientist_R-1", "reqId": "R-1",
         "location": "Mumbai, India", "descriptionText": "Data Scientist: Python, SQL, machine learning, XGBoost, "
                                                         "A/B testing and forecasting.", "status": "open", "postedDate": today},
    ]
    (tmp / "jobs.json").write_text(json.dumps(jobs))
    os.environ.update({
        "PRIVATE_DIR": str(priv), "DATABASE_URL": f"sqlite:///{priv}/applications.db",
        "CHECKPOINT_DB": str(priv / "checkpoints" / "graph.db"), "BROWSER_PROFILE_DIR": str(priv / "browser_profile"),
        "JOBS_FILE": str(tmp / "jobs.json"), "ALLOW_LOCAL_TEST_PORTALS": "true", "APP_PORT": str(port),
        "LLM_MODEL": "",
    })
    print(f"Mock portals on {b}. Demo app on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    import uvicorn

    try:
        uvicorn.run("backend.main:app", host="127.0.0.1", port=port, log_level="warning")
    finally:
        srv.stop()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
