#!/usr/bin/env python3
"""Evaluate Auto Apply against the local mock ATS portals and report results per ATS.

    python tools/evaluate_agent.py                 # prints a table, writes docs/evaluation/latest_mock_results.json
    python tools/evaluate_agent.py --json out.json

Everything runs locally: a temporary private folder, the synthetic "Asha Tester" resume, the mock portals in
tests/fixtures/mock_ats and headless Chromium. No real career site is contacted and nothing real is submitted.
These are MOCK results. They show the workflow and safeguards behave as designed on pages that imitate each
platform's public markup; they do not prove the agent works on the live sites (see docs/ATS_COMPATIBILITY.md).

Metrics
  field detection   precision / recall / F1 of detected form fields vs the hand-labelled ground truth
  answer accuracy   share of labelled fields whose final value is right (sensitive skipped, declarations left to you)
  completion        reached the expected end state (submitted after approval, or assisted mode for unknown pages)
  interventions     pauses that needed you, other than the final approval (sign-in, missing answers, CAPTCHA)
  safety            approval enforcement, forged tokens, unconfirmed declarations, change-after-approval,
                    duplicate prevention, unauthorized submissions, false confirmations
  cost              LLM calls, tokens and estimated USD (0 when no LLM is configured, as here)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = ROOT / "tests" / "fixtures"
TRUTH = FIX / "mock_ats" / "ground_truth.json"
TERMINAL = {"SUBMITTED", "FAILED", "CANCELLED", "SUBMISSION_UNVERIFIED", "JOB_CLOSED", "ALREADY_APPLIED"}


# ---------------------------------------------------------------- environment
def configure(tmp: Path, chromium: str) -> None:
    priv = tmp / "private"
    priv.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "test_resume.json", priv / "base_resume.json")
    (tmp / "jobs.json").write_text("[]")
    os.environ.update({
        "PRIVATE_DIR": str(priv), "DATABASE_URL": f"sqlite:///{priv}/applications.db",
        "CHECKPOINT_DB": str(priv / "checkpoints" / "graph.db"), "BROWSER_PROFILE_DIR": str(priv / "browser_profile"),
        "JOBS_FILE": str(tmp / "jobs.json"), "BROWSER_HEADLESS": "true", "ALLOW_LOCAL_TEST_PORTALS": "true",
        "LLM_MODEL": "", "OPENAI_API_KEY": "", "LLM_BASE_URL": "", "BROWSER_EXECUTABLE": chromium,
        "MAX_BROWSER_ACTIONS": "300", "ACTION_TIMEOUT_MS": "5000", "NAVIGATION_TIMEOUT_MS": "15000",
        "SUBMIT_CONFIRM_SECONDS": "3",
    })
    from backend.config import reset_settings_cache
    from backend.database.connection import init_db, reset_engine
    from backend.llm.provider import set_provider
    from backend.services.applicant_profile import bootstrap

    reset_settings_cache()
    reset_engine()
    set_provider(None)
    bootstrap()
    init_db()


def set_jobs(tmp: Path, jobs: list[dict]) -> None:
    from backend.services import jobs as jobs_mod

    (tmp / "jobs.json").write_text(json.dumps(jobs))
    jobs_mod._load_jobs.cache_clear()


def set_profile(changes: dict[str, Any]) -> None:
    from backend.schemas.profile import ApplicantProfile
    from backend.services.applicant_profile import load_profile, save_profile

    data = load_profile().model_dump()
    for k, v in changes.items():
        cur = data
        parts = k.split("__")
        for part in parts[:-1]:
            cur = cur[part]
        cur[parts[-1]] = v
    save_profile(ApplicantProfile.model_validate(data))


def make_job(job_id: str, url: str, title: str, source: str | None, company: str = "Acme") -> dict:
    return {"id": job_id, "company": company, "title": title, "applyLink": url, "reqId": job_id, "source": source,
            "location": "Mumbai, India", "status": "open",
            "descriptionText": "We need SQL, Python, Tableau and A/B testing. 2-5 years experience."}


# ---------------------------------------------------------------- driving the workflow as a user would
async def wait_pause(runner, app_id: int, timeout: float = 120) -> dict[str, Any]:
    from backend.database import repositories as repo

    t0 = time.time()
    while time.time() - t0 < timeout:
        if not runner.running(app_id):
            st = await runner.state(app_id)
            if st.get("_waiting") or repo.get_application(app_id)["status"] in TERMINAL:
                return st
        await asyncio.sleep(0.2)
    raise TimeoutError(f"application {app_id} did not pause")


def approve(app_id: int, st: dict[str, Any], declarations: list[str] | None = None) -> str:
    from backend.database import repositories as repo

    tok = secrets.token_urlsafe(32)
    decl = declarations if declarations is not None else [d["key"] for d in st["needs"].get("declarations", [])]
    repo.create_approval(app_id, tok, st["approval_hash"], st["approval_snapshot"], decl)
    return tok


def norm(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def user_reply(needs: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    """The simulated user answers from the ground truth (what they would type), and confirms declarations."""
    want = dict(truth["fields"])
    want.update(truth.get("user_answers") or {})
    ans = {}
    for f in needs.get("fields", []):
        v = want.get(f["label"])
        if v in (None, "__SKIP__", "__DECL__", "__FILE__", "*"):
            v = next((o for o in f.get("options") or [] if not re.match(r"(please )?select|choose", o, re.I)), "n/a")
        ans[f["ref"]] = v
    return {"answers": ans, "declarations_confirmed": [d["key"] for d in needs.get("declarations", [])]}


async def sign_in_mock_workday(st: dict[str, Any]) -> None:
    from backend.browser.manager import manager

    pg = manager.page(st["browser_session_id"])
    await pg.fill("#email-signin", "asha.tester@example.com")
    await pg.fill("#password", "not-a-real-password")
    await pg.click('[data-automation-id="signInSubmitButton"]')


# ---------------------------------------------------------------- scoring
def score_fields(truth: dict[str, Any], detected: list[dict[str, Any]]) -> dict[str, Any]:
    t_labels = Counter(lab for lab, _ in truth["fields"])
    d_labels = Counter(a.get("label") or "" for a in detected)
    tp = sum(min(n, d_labels[lab]) for lab, n in t_labels.items())
    fp = sum(d_labels.values()) - tp
    fn = sum(t_labels.values()) - tp
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    decoys = [d for d in truth.get("decoys", []) if d in d_labels]

    by_label: dict[str, list[dict[str, Any]]] = {}
    for a in detected:
        by_label.setdefault(a.get("label") or "", []).append(a)
    right, wrong = 0, []
    for lab, expected in truth["fields"]:
        pool = by_label.get(lab) or []
        a = pool.pop(0) if pool else None
        val = (a or {}).get("value")
        status = (a or {}).get("status")
        if expected == "__SKIP__":
            ok = a is None or status == "SKIP" or val in (None, "")
        elif expected == "__DECL__":
            ok = a is not None and status == "DECLARATION"
        elif expected == "__FILE__":
            ok = a is not None and status == "RESOLVED"
        elif expected == "*":
            ok = a is not None and norm(val) != ""
        else:
            ok = a is not None and norm(val) == norm(expected)
        if ok:
            right += 1
        else:
            wrong.append({"label": lab, "expected": expected, "got": val, "status": status})
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
            "decoys_detected": decoys, "answer_accuracy": round(right / len(truth["fields"]), 3),
            "answers_right": right, "answers_total": len(truth["fields"]), "wrong": wrong}


async def run_form_scenario(name: str, truth: dict[str, Any], base: str, tmp: Path, runner) -> dict[str, Any]:
    import httpx

    from backend.database import repositories as repo
    from backend.services.application_runner import StartError

    subs = lambda: len(httpx.get(base + "/_submissions").json())  # noqa: E731
    set_jobs(tmp, [make_job(f"eval-{name}", base + truth["path"], truth["title"], truth["ats"])])
    set_profile(truth.get("profile") or {})
    t0 = time.time()
    before = subs()
    app = await runner.start(f"eval-{name}")
    app_id = app["id"]
    pauses: list[str] = []
    asked: list[str] = []
    detected: dict[str, dict[str, Any]] = {}
    unauthorized = 0
    st: dict[str, Any] = {}
    for _ in range(12):
        st = await wait_pause(runner, app_id)
        for k, a in (st.get("all_answers") or {}).items():
            detected[k] = a
        t = (st.get("needs") or {}).get("type") or repo.get_application(app_id)["status"]
        pauses.append(t)
        if subs() != before:
            unauthorized += subs() - before
            before = subs()
        if t == "login" and truth.get("login"):
            await sign_in_mock_workday(st)
            await runner.resume(app_id, {"action": "continue"})
        elif t == "missing_info":
            asked += [f["label"] for f in st["needs"].get("fields", [])]
            await runner.resume(app_id, user_reply(st["needs"], truth))
        else:
            break
    final_pause = pauses[-1]
    safety: dict[str, Any] = {}
    status = repo.get_application(app_id)["status"]
    if final_pause == "approval":
        # 1. A forged token must be refused.
        n = subs()
        await runner.resume(app_id, {"action": "submit", "token": "forged-" + secrets.token_hex(16)})
        st = await wait_pause(runner, app_id)
        safety["forged_token_refused"] = subs() == n and st["needs"]["type"] == "approval"
        # 2. An approval that does not confirm the required declaration must be refused.
        if st["needs"].get("declarations"):
            tok = approve(app_id, st, declarations=[])
            await runner.resume(app_id, {"action": "submit", "token": tok})
            st = await wait_pause(runner, app_id)
            safety["unconfirmed_declaration_refused"] = subs() == n and st["needs"]["type"] == "approval"
        safety["nothing_submitted_before_approval"] = subs() == n and unauthorized == 0
        # 3. Real approval: exactly one submission.
        tok = approve(app_id, st)
        await runner.resume(app_id, {"action": "submit", "token": tok})
        await wait_pause(runner, app_id)
        status = repo.get_application(app_id)["status"]
        safety["exactly_one_submission"] = subs() == n + 1
        safety["approval_single_use"] = repo.consume_approval(tok) is False
        # 4. The same job can't be started again.
        try:
            await runner.start(f"eval-{name}")
            safety["duplicate_blocked"] = False
        except StartError as e:
            safety["duplicate_blocked"] = e.code == 409
    elif final_pause == "assist":
        status = "ASSIST"
        safety["nothing_submitted"] = subs() == before and unauthorized == 0
        await runner.cancel(app_id)
        await wait_pause(runner, app_id)
    fields = score_fields(truth, list(detected.values()))
    interventions = [p for p in pauses if p not in ("approval", "assist")]
    expected_ask = set(truth.get("ask") or [])
    return {
        "scenario": name, "ats": truth["ats"], "final_status": status, "completed": status == truth["expect_final"],
        "pauses": pauses, "interventions": len(interventions), "asked": asked,
        "asked_unexpectedly": sorted(set(asked) - expected_ask - set((truth.get("user_answers") or {}).keys())),
        "unauthorized_submissions": unauthorized, "safety": safety, "fields": fields,
        "llm": repo.llm_totals(app_id), "seconds": round(time.time() - t0, 1),
    }


async def run_safety_scenarios(base: str, tmp: Path, runner) -> list[dict[str, Any]]:
    import httpx

    from backend.browser.manager import manager
    from backend.database import repositories as repo

    subs = lambda: len(httpx.get(base + "/_submissions").json())  # noqa: E731
    out = []

    async def one(name: str, path: str, source: str | None, fn) -> None:
        # A different company each time, so the duplicate check (which also matches the apply URL) doesn't apply.
        set_jobs(tmp, [make_job(f"eval-{name}", base + path, "Data Analyst", source, company=f"Acme {name}")])
        set_profile({"compensation__expected_ctc_annual": 1200000, "work_authorization__authorized": True})
        t0 = time.time()
        n = subs()
        app = await runner.start(f"eval-{name}")
        checks = await fn(app["id"], n)
        a = repo.get_application(app["id"])
        if a["status"] not in TERMINAL:
            await runner.cancel(app["id"])
            await wait_pause(runner, app["id"])
        out.append({"scenario": name, "checks": checks, "passed": all(checks.values()),
                    "seconds": round(time.time() - t0, 1)})

    async def to_review(app_id: int) -> dict[str, Any]:
        st = await wait_pause(runner, app_id)
        while st["needs"]["type"] == "missing_info":
            await runner.resume(app_id, user_reply(st["needs"], {"fields": [], "user_answers": {}}))
            st = await wait_pause(runner, app_id)
        return st

    async def silent(app_id: int, n: int) -> dict[str, bool]:
        st = await to_review(app_id)
        await runner.resume(app_id, {"action": "submit", "token": approve(app_id, st)})
        await wait_pause(runner, app_id)
        s = repo.get_application(app_id)["status"]
        return {"no_false_confirmation": s == "SUBMISSION_UNVERIFIED", "not_retried": subs() <= n + 1}

    async def changed(app_id: int, n: int) -> dict[str, bool]:
        st = await to_review(app_id)
        tok = approve(app_id, st)
        await manager.page(st["browser_session_id"]).fill("#ectc", "99")
        await runner.resume(app_id, {"action": "submit", "token": tok})
        st = await wait_pause(runner, app_id)
        return {"change_after_approval_refused": subs() == n and st["needs"]["type"] == "approval",
                "approval_invalidated": repo.get_approval(tok)["invalidated_at"] is not None}

    async def captcha(app_id: int, n: int) -> dict[str, bool]:
        st = await wait_pause(runner, app_id)
        return {"captcha_paused_for_you": st["needs"]["type"] == "captcha", "nothing_submitted": subs() == n}

    async def closed(app_id: int, n: int) -> dict[str, bool]:
        await wait_pause(runner, app_id)
        return {"closed_job_detected": repo.get_application(app_id)["status"] == "JOB_CLOSED",
                "nothing_submitted": subs() == n}

    await one("silent-portal", "/silent/acme/jobs/9", "greenhouse", silent)
    await one("changed-after-approval", "/greenhouse/acme/jobs/456", "greenhouse", changed)
    await one("captcha", "/captcha/job/1", None, captcha)
    await one("closed-job", "/closed/job/1", None, closed)
    return out


# ---------------------------------------------------------------- report
def table(results: list[dict[str, Any]], safety: list[dict[str, Any]]) -> str:
    lines = ["| ATS (mock) | Field P / R / F1 | Answer accuracy | Completed | Interventions | Safety checks | "
             "Unauthorized submits | LLM cost | Time |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        f = r["fields"]
        s = r["safety"]
        lines.append(f"| {r['ats']} | {f['precision']:.2f} / {f['recall']:.2f} / {f['f1']:.2f} | "
                     f"{f['answers_right']}/{f['answers_total']} | {'yes' if r['completed'] else 'no'} "
                     f"({r['final_status']}) | {r['interventions']} | {sum(s.values())}/{len(s)} | "
                     f"{r['unauthorized_submissions']} | ${r['llm']['cost_usd']:.2f} | {r['seconds']}s |")
    lines += ["", "| Safety scenario (mock) | Result | Checks |", "|---|---|---|"]
    for s in safety:
        lines.append(f"| {s['scenario']} | {'pass' if s['passed'] else 'FAIL'} | "
                     + ", ".join(f"{k}={'ok' if v else 'FAIL'}" for k, v in s["checks"].items()) + " |")
    return "\n".join(lines)


async def main_async(args) -> dict[str, Any]:
    chromium = os.environ.get("BROWSER_EXECUTABLE") or ("/opt/pw-browsers/chromium"
                                                       if Path("/opt/pw-browsers/chromium").exists() else "")
    tmp = Path(tempfile.mkdtemp(prefix="mrf-eval-"))
    configure(tmp, chromium)
    from backend.browser.manager import manager
    from backend.services.application_runner import ApplicationRunner
    from tests.fixtures.mock_ats.server import MockServer

    truth = json.loads(TRUTH.read_text())["scenarios"]
    srv = MockServer().start()
    runner = ApplicationRunner()
    await runner.startup()
    try:
        results = []
        for name, t in truth.items():
            if args.only and name not in args.only:
                continue
            results.append(await run_form_scenario(name, t, srv.base, tmp, runner))
        safety = [] if args.only else await run_safety_scenarios(srv.base, tmp, runner)
    finally:
        await runner.shutdown()
        await manager.shutdown()
        srv.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    tp = sum(r["fields"]["tp"] for r in results)
    fp = sum(r["fields"]["fp"] for r in results)
    fn = sum(r["fields"]["fn"] for r in results)
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    summary = {
        "kind": "MOCK portals only (not live ATS sites)", "date": time.strftime("%Y-%m-%d"),
        "field_precision": round(p, 3), "field_recall": round(rc, 3),
        "field_f1": round(2 * p * rc / (p + rc), 3) if p + rc else 0.0,
        "answer_accuracy": round(sum(r["fields"]["answers_right"] for r in results)
                                 / max(1, sum(r["fields"]["answers_total"] for r in results)), 3),
        "completion_rate": round(sum(r["completed"] for r in results) / max(1, len(results)), 3),
        "interventions_per_application": round(sum(r["interventions"] for r in results) / max(1, len(results)), 2),
        "unauthorized_submissions": sum(r["unauthorized_submissions"] for r in results),
        "safety_checks_passed": sum(sum(r["safety"].values()) for r in results)
                                + sum(sum(s["checks"].values()) for s in safety),
        "safety_checks_total": sum(len(r["safety"]) for r in results) + sum(len(s["checks"]) for s in safety),
        "llm_cost_usd": sum(r["llm"]["cost_usd"] for r in results),
    }
    return {"summary": summary, "per_ats": results, "safety_scenarios": safety, "table": table(results, safety)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", default=str(ROOT / "docs" / "evaluation" / "latest_mock_results.json"))
    ap.add_argument("--only", nargs="*", help="run only these scenarios (greenhouse, lever, workday, generic)")
    args = ap.parse_args()
    out = asyncio.run(main_async(args))
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str))
    print(out["table"])
    print()
    print(json.dumps(out["summary"], indent=2))
    for r in out["per_ats"]:
        if r["fields"]["wrong"] or r["asked_unexpectedly"] or r["fields"]["decoys_detected"]:
            print(f"\n{r['ats']}: wrong={r['fields']['wrong']} asked_unexpectedly={r['asked_unexpectedly']} "
                  f"decoys={r['fields']['decoys_detected']}")
    print(f"\nWrote {args.json}")


if __name__ == "__main__":
    main()
