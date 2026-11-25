"""The Auto Apply workflow as a LangGraph state graph with SQLite checkpoints and human interrupts.

    start_check -> analyze -> profile -> tailor -> open_browser -> auth -> inspect -> resolve
      resolve --missing info--> ask (interrupt) --> resolve
      resolve -> fill -> validate -> route_page
      route_page --next page--> auth ;  --unknown page--> assist (interrupt) ;  --review--> review
      review -> approval (interrupt) --submit--> submit -> finish
                                     --edit--> resolve ; --cancel--> cancel ; --resume--> swap_resume -> review
      auth --login / OTP / CAPTCHA--> wait_login (interrupt) --> auth

Nodes are thin: real work lives in services, adapters and the executor. Browser pages are looked up
by session id at the start of each node; if the browser went away (restart, closed window), the
workflow re-opens the application from its saved state.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import re
import time
import traceback
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from backend.agents.answer_resolver import Context, resolve_answers
from backend.agents.job_analyzer import analyze_job
from backend.agents.state import ApplicationState
from backend.agents.validator import answer_rows, build_snapshot, missing_items, review_warnings, snapshot_hash
from backend.browser import ats_detector
from backend.browser.action_executor import ActionBudgetExceeded, RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter
from backend.browser.adapters.registry import get_adapter
from backend.browser.ai_fallback import plan_and_act
from backend.browser.manager import manager
from backend.browser.submission_guard import SubmissionGuard, _decl_key
from backend.config import get_settings
from backend.database import repositories as repo
from backend.database.models import WorkflowStatus as WS
from backend.llm.provider import Budget
from backend.llm.schemas import JobAnalysis
from backend.schemas.forms import AnswerProposal, FormField
from backend.security.url_policy import URLNotAllowed, URLPolicy
from backend.services import answer_memory, resume_service
from backend.services.applicant_profile import load_base_resume, load_profile
from backend.services.event_stream import bus
from backend.services.jobs import ats_hint, company_hosts, get_job
from backend.services.normalize import classify, normalize_question

log = logging.getLogger(__name__)
Node = Callable[[ApplicationState], Awaitable[dict[str, Any]]]

_cancelled: set[int] = set()


def request_cancel(app_id: int) -> None:
    _cancelled.add(app_id)


def clear_cancel(app_id: int) -> None:
    _cancelled.discard(app_id)


class WorkflowLimit(Exception):
    pass


# ---------------------------------------------------------------- helpers
def emit(state: ApplicationState, step: str, message: str, st: str = "done", **data: Any) -> None:
    bus.publish(state["application_id"], "step", message, step=step, state=st, data=data)


def set_status(state: ApplicationState, status: WS, detail: str | None = None, **extra: Any) -> dict[str, Any]:
    repo.set_status(state["application_id"], status, detail, **extra)
    bus.publish(state["application_id"], "status", detail or status.value, step="status", state=status.value)
    return {"status": status.value}


def metrics(state: Mapping[str, Any]) -> dict[str, Any]:
    m = dict(state.get("metrics") or {})
    for k in ("browser_actions", "llm_calls", "llm_tokens", "human_interventions", "pages"):
        m.setdefault(k, 0)
    return m


def budget_for(state: ApplicationState) -> Budget:
    s, m = get_settings(), metrics(state)
    return Budget(max_calls=max(0, s.max_llm_calls - m["llm_calls"]), max_tokens=max(0, s.max_llm_tokens - m["llm_tokens"]))


def merge_budget(m: dict[str, Any], b: Budget) -> dict[str, Any]:
    m["llm_calls"] += b.calls
    m["llm_tokens"] += b.tokens
    return m


def policy_for(state: Mapping[str, Any]) -> URLPolicy:
    s = get_settings()
    return URLPolicy(state["apply_url"], state.get("ats_type"), company_hosts(state.get("company", "")) +
                     s.extra_allowed_hosts, allow_local=s.allow_local_test_portals)


def executor_for(state: Mapping[str, Any], page) -> RestrictedExecutor:
    s, m = get_settings(), metrics(state)
    return RestrictedExecutor(page, policy_for(state), max_actions=max(1, s.max_browser_actions - m["browser_actions"]))


def node(name: str) -> Callable[[Node], Node]:
    """Wrap a node with cancellation checks, step/time limits, metrics and safe failure."""
    def deco(fn: Node) -> Node:
        @functools.wraps(fn)
        async def run(state: ApplicationState) -> dict[str, Any]:
            app_id = state["application_id"]
            s = get_settings()
            steps = int(state.get("step_count", 0)) + 1
            if app_id in _cancelled and name not in ("cancel", "finish"):
                return {"route": "cancel", "step_count": steps}
            if steps > s.max_workflow_steps and name not in ("fail", "cancel", "finish"):
                return {"route": "fail", "error": f"workflow step limit reached ({s.max_workflow_steps})",
                        "step_count": steps}
            if float(state.get("active_seconds", 0)) > s.max_workflow_seconds and name not in ("fail", "cancel", "finish"):
                return {"route": "fail", "error": "workflow time limit reached", "step_count": steps}
            t0 = time.monotonic()
            try:
                out = await fn(state)
            except GraphBubbleUp:  # interrupts must reach LangGraph untouched
                raise
            except (ActionBudgetExceeded, WorkflowLimit) as e:
                out = {"route": "fail", "error": str(e)}
            except URLNotAllowed as e:
                out = {"route": "ask", "needs": {"type": "blocked", "message": f"Stopped: {e}. Go back to the "
                       "application page in the browser, then press Continue.", "fields": [], "declarations": []}}
                set_status(state, WS.WAITING_FOR_USER, str(e))
            except Exception as e:  # never crash the server; record and fail safely
                log.error("node %s failed: %s", name, traceback.format_exc(limit=3))
                sid = state.get("browser_session_id")
                if sid:
                    await manager.screenshot(sid, f"app{app_id}-{name}-error")
                out = {"route": "fail", "error": f"{name}: {type(e).__name__}: {str(e)[:300]}"}
            out["step_count"] = steps
            out["active_seconds"] = float(state.get("active_seconds", 0)) + (time.monotonic() - t0)
            return out
        return run
    return deco


def job_of(state: ApplicationState) -> dict[str, Any]:
    j = get_job(state["job_id"])
    if j is None:
        raise WorkflowLimit("this job is no longer in your feed")
    return j


def page_of(state: ApplicationState):
    return manager.page(state.get("browser_session_id"))


def adapter_of(state: ApplicationState) -> BaseATSAdapter:
    return get_adapter(state.get("ats_type"))


def fields_from(state: ApplicationState) -> list[FormField]:
    return [FormField.model_validate(f) for f in state.get("fields") or []]


def answers_from(state: ApplicationState) -> list[AnswerProposal]:
    return [AnswerProposal.model_validate(a) for a in state.get("answers") or []]


def heading_of(info: dict[str, Any]) -> str:
    hs = [h for h in info.get("headings", []) if h]
    return hs[0] if hs else "Application page"


# ---------------------------------------------------------------- nodes
@node("start_check")
async def n_start_check(state: ApplicationState) -> dict[str, Any]:
    set_status(state, WS.PREPARING, "Preparing your application")
    job = job_of(state)
    if str(job.get("status") or "open") == "closed":
        emit(state, "job_available", "This job is marked closed in your feed", "failed")
        return {"route": "end_status", "status": WS.JOB_CLOSED.value, "error": "job closed"}
    emit(state, "job_available", "Job availability verified (open in your feed)")
    return {"route": "analyze", "metrics": metrics(state), "explicit_answers": state.get("explicit_answers") or {},
            "all_answers": {}, "declarations": [], "confirmed_declarations": [], "warnings": [],
            "resume_uploaded_pages": [], "page_index": 0, "page_attempts": 0}


@node("analyze")
async def n_analyze(state: ApplicationState) -> dict[str, Any]:
    job = job_of(state)
    b = budget_for(state)
    a = await asyncio.to_thread(analyze_job, str(job.get("title") or ""), str(job.get("descriptionText") or ""),
                                budget=b, app_id=state["application_id"], use_llm=load_profile().allow_llm_processing)
    must = [s.keyword for s in a.skills if s.mandatory]
    emit(state, "job_analyzed", f"Job description analyzed: {len(a.skills)} technical skills found "
                                f"({len(must)} required)", skills=[s.keyword for s in a.skills][:30])
    return {"route": "profile", "analysis": a.model_dump(), "metrics": merge_budget(metrics(state), b)}


@node("profile")
async def n_profile(state: ApplicationState) -> dict[str, Any]:
    resume = load_base_resume()
    if resume is None:
        return {"route": "fail", "error": "private/base_resume.json is missing. Run scripts/init_private.py first."}
    p = load_profile()
    yrs = p.total_experience_years()
    emit(state, "profile_loaded", f"Applicant profile loaded ({yrs if yrs is not None else 'unknown'} years of "
                                  "verified experience)")
    return {"route": "tailor"}


@node("tailor")
async def n_tailor(state: ApplicationState) -> dict[str, Any]:
    job = job_of(state)
    choice = state.get("resume_choice") or "tailored"
    warnings = list(state.get("warnings") or [])
    b = budget_for(state)
    version = None
    report = None
    if choice == "tailored":
        if not get_settings().enable_resume_tailoring or not str(job.get("descriptionText") or "").strip():
            return {"route": "fail", "error": "Tailoring needs to be enabled and the listing needs a job description. "
                    "Choose Original explicitly if you want to continue with your base resume."}
        try:
            version = resume_service.build_tailored(job, JobAnalysis.model_validate(state.get("analysis") or {}),
                                                    budget=b, app_id=state["application_id"])
            report = version["report"]
            emit(state, "skills_tailored", f"Technical skills tailored: +{len(report['added_keywords'])} added, "
                                           f"-{len(report['removed_keywords'])} removed, "
                                           f"{len(report['unsupported_keywords'])} unsupported left out",
                 report={k: report[k] for k in ("retained_keywords", "added_keywords", "removed_keywords",
                                                "unsupported_keywords")})
        except Exception as e:
            return {"route": "fail", "error": f"Tailoring failed ({type(e).__name__}). Check your base resume or "
                    "choose Original explicitly."}
    if version is None:
        version = resume_service.build_original(job)
        if state.get("resume_choice") == "original":
            emit(state, "skills_tailored", "Using your original resume (no tailoring)", "skipped")
    emit(state, "resume_generated", f"Resume generated: {version['file_name']}", file=version["file_name"],
         resume_version_id=version["id"])
    repo.update_application(state["application_id"], resume_version_id=version["id"], resume_choice=choice)
    return {"route": "open_browser", "resume_choice": choice, "resume_version_id": version["id"],
            "resume_path": version["file_path"], "resume_sha": version["sha256"], "tailoring_report": report,
            "warnings": warnings, "metrics": merge_budget(metrics(state), b)}


@node("open_browser")
async def n_open_browser(state: ApplicationState) -> dict[str, Any]:
    set_status(state, WS.OPENING_BROWSER, "Opening the official application page")
    job = job_of(state)
    hint = state.get("ats_type") or ats_hint(job)
    ats = ats_detector.detect_from_host(policy_for({**state, "ats_type": None}).apply_host) or hint or "generic"
    await manager.close_session(state.get("browser_session_id"))
    pol = policy_for({**state, "ats_type": ats})
    sid = await manager.open_session(pol)
    page = manager.page(sid)
    if page is None:
        raise RuntimeError("the browser window could not be opened")
    st = {**state, "ats_type": ats, "browser_session_id": sid}
    ex = executor_for(st, page)
    adapter = get_adapter(ats)
    await adapter.open_application(page, job, ex)
    detected, how = await ats_detector.detect(page, hint)
    m = metrics(state)
    m["browser_actions"] += ex.stats.actions
    emit(state, "browser_opened", f"Browser opened at the official {detected.replace('_', ' ').title()} portal "
                                  f"(detected by {how})", ats=detected)
    repo.update_application(state["application_id"], ats_type=detected)
    return {"route": "auth", "browser_session_id": sid, "ats_type": detected, "ats_how": how, "metrics": m,
            "page_index": 0, "page_attempts": 0, "resume_uploaded_pages": [],
            # answers from pages already filled before a restart must be filled again on the new page refs
            "all_answers": {}}


@node("auth")
async def n_auth(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        emit(state, "browser_opened", "The browser window was closed; reopening the application", "running")
        return {"route": "open_browser"}
    manager.set_guard(state["browser_session_id"], True)
    ex = executor_for(state, page)
    ex.check_url()
    adapter = adapter_of(state)
    info = await adapter.inspect_fields(page, state.get("page_index", 0))
    status = await adapter.detect_status(page, info)
    if status == "ALREADY_APPLIED":
        emit(state, "form_detected", "The portal says you have already applied for this job", "failed")
        return {"route": "end_status", "status": WS.ALREADY_APPLIED.value}
    if status == "JOB_CLOSED":
        emit(state, "form_detected", "The portal says this job is closed", "failed")
        return {"route": "end_status", "status": WS.JOB_CLOSED.value}
    if info.get("has_captcha"):
        set_status(state, WS.WAITING_FOR_LOGIN, "A CAPTCHA is showing")
        manager.set_guard(state["browser_session_id"], False)
        emit(state, "waiting_login", "CAPTCHA on the page: solve it in the browser window, then press Continue",
             "waiting")
        return {"route": "wait_login", "needs": {"type": "captcha", "message": "Solve the CAPTCHA in the browser "
                "window, then press Continue. It is never solved automatically.", "fields": [], "declarations": []}}
    if await adapter.detect_login(page, info):
        set_status(state, WS.WAITING_FOR_LOGIN, "Sign-in needed")
        manager.set_guard(state["browser_session_id"], False)
        emit(state, "waiting_login", "Sign in (or create an account / enter the code) in the browser window, then "
                                     "press Continue", "waiting")
        return {"route": "wait_login", "needs": {"type": "login", "message": "Sign in, create an account or enter "
                "the one-time code in the browser window, then press Continue. Your password is never filled "
                "or stored.", "fields": [], "declarations": []}}
    return {"route": "inspect"}


@node("wait_login")
async def n_wait_login(state: ApplicationState) -> dict[str, Any]:
    value = interrupt(state.get("needs") or {"type": "login"})
    m = metrics(state)
    m["human_interventions"] += 1
    if isinstance(value, dict) and value.get("action") == "cancel":
        return {"route": "cancel", "metrics": m}
    return {"route": "auth", "needs": None, "metrics": m}


@node("inspect")
async def n_inspect(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "open_browser"}
    set_status(state, WS.FILLING_FORM, "Reading the application form")
    adapter = adapter_of(state)
    ex = executor_for(state, page)
    info = await adapter.inspect_fields(page, state.get("page_index", 0))
    m = metrics(state)
    if await adapter.prepare_page(page, ex, load_profile(), info):
        info = await adapter.inspect_fields(page, state.get("page_index", 0))
    if not info["fields"] and not await adapter.detect_review_page(page, info):
        # Maybe still on the job description: try the Apply entry once.
        if await adapter.enter_application(page, ex):
            info = await adapter.inspect_fields(page, state.get("page_index", 0))
            if info.get("has_captcha") or await adapter.detect_login(page, info):
                return {"route": "auth", "metrics": m}
    m["browser_actions"] += ex.stats.actions
    fields = info["fields"]
    if state.get("page_index", 0) == 0 and not state.get("fields"):
        emit(state, "form_detected", f"Application form detected ({len(fields)} fields on the first page)")
    heading = heading_of(info)
    decls = [d for d in (state.get("declarations") or []) if d["page_index"] != state.get("page_index", 0)]
    has_next = adapter.next_control(info) is not None
    for f in fields:
        if f.type == "checkbox" and not f.options and (classify(f.label)[1] == "declaration"
                                                       or f.sensitivity == "declaration"):
            f.sensitivity = "declaration"
            f.category = "declaration"
            decls.append({"key": _decl_key(f.label), "label": f.label, "page_index": state.get("page_index", 0),
                          "required": f.required, "ref": f.ref, "final": not has_next})
    return {"route": "resolve", "fields": [f.model_dump() for f in fields], "page_heading": heading,
            "page_url": page.url, "declarations": decls, "metrics": m}


@node("resolve")
async def n_resolve(state: ApplicationState) -> dict[str, Any]:
    job = job_of(state)
    fields = fields_from(state)
    ctx = Context(load_profile(), load_base_resume(), job, state.get("explicit_answers") or {})
    b = budget_for(state)
    answers = await asyncio.to_thread(resolve_answers, fields, ctx, budget=b, app_id=state["application_id"])
    pi = state.get("page_index", 0)
    all_answers = {k: v for k, v in (state.get("all_answers") or {}).items() if not k.startswith(f"{pi}:")}
    for a in answers:
        all_answers[f"{pi}:{a.ref}"] = a.model_dump()
    missing = [a for a in answers if a.status == "HUMAN_INPUT_REQUIRED"]
    confirmed = set(state.get("confirmed_declarations") or [])
    decl_needed = [d for d in state.get("declarations") or []
                   if d["page_index"] == pi and d["required"] and not d.get("final") and d["key"] not in confirmed]
    out = {"fields": [f.model_dump() for f in fields], "answers": [a.model_dump() for a in answers], "all_answers": all_answers,
           "metrics": merge_budget(metrics(state), b)}
    if missing or decl_needed:
        by_ref = {f.ref: f for f in fields}
        needs = {"type": "missing_info", "page": state.get("page_heading"),
                 "message": "A few answers need you before this page can be completed.",
                 "fields": [{"ref": a.ref, "label": a.label, "type": by_ref[a.ref].type if a.ref in by_ref else "text",
                             "options": [o.label for o in by_ref[a.ref].options] if a.ref in by_ref else [],
                             "required": True, "sensitive": a.sensitive, "reason": a.reason,
                             "category": a.category, "company_specific": a.category in answer_memory.COMPANY_SPECIFIC}
                            for a in missing],
                 "declarations": [{"key": d["key"], "label": d["label"]} for d in decl_needed]}
        set_status(state, WS.WAITING_FOR_USER, f"{len(missing)} answer(s) and {len(decl_needed)} declaration(s) "
                                               "need you")
        emit(state, "waiting_user", f"Waiting for you: {len(missing) + len(decl_needed)} item(s) on "
                                    f"“{state.get('page_heading')}”", "waiting")
        return {**out, "route": "ask", "needs": needs}
    return {**out, "route": "fill"}


@node("ask")
async def n_ask(state: ApplicationState) -> dict[str, Any]:
    value = interrupt(state.get("needs") or {"type": "missing_info"})
    m = metrics(state)
    m["human_interventions"] += 1
    if not isinstance(value, dict) or value.get("action") == "cancel":
        return {"route": "cancel", "metrics": m}
    if value.get("action") == "verify_manual_submission" and (state.get("needs") or {}).get("type") == "assist":
        page = page_of(state)
        portal_confirmed, ref = False, None
        if page is not None and policy_for(state).is_allowed(page.url):
            portal_confirmed, ref = await adapter_of(state).detect_confirmation(page)
        emit(state, "submitted", "Portal confirmed your manual submission" if portal_confirmed else
             "Manual submission could not be verified", "done" if portal_confirmed else "warning")
        return {"route": "finish", "submission_status": "SUBMITTED" if portal_confirmed else "SUBMISSION_UNVERIFIED",
                "confirmation_ref": ref, "metrics": m}
    explicit = dict(state.get("explicit_answers") or {})
    fields = {f.ref: f for f in fields_from(state)}
    job = job_of(state)
    country = load_profile().country or "India"
    remember = set(value.get("remember") or [])
    for ref, v in (value.get("answers") or {}).items():
        f = fields.get(ref)
        if v in (None, "") or f is None or f.sensitivity in ("credential", "declaration"):
            continue
        explicit[ref] = str(v)
        explicit[normalize_question(f.label)] = str(v)
        if ref in remember:
            try:
                answer_memory.remember(f.label, str(v), company=job.get("company"),
                                       country=country, reuse_allowed=True, category=f.category,
                                       role=str(job.get("title") or "") if f.category == "company_interest" else None,
                                       scope_company=f.sensitivity == "sensitive" or f.category in answer_memory.COMPANY_SPECIFIC)
            except ValueError:
                pass
    confirmed = list(dict.fromkeys(list(state.get("confirmed_declarations") or []) +
                                   [str(k) for k in value.get("declarations_confirmed") or []]))
    route = "inspect" if (state.get("needs") or {}).get("type") in ("blocked", "errors", "assist") else "resolve"
    return {"route": route, "explicit_answers": explicit, "confirmed_declarations": confirmed, "needs": None,
            "metrics": m, "page_attempts": 0 if route == "inspect" else state.get("page_attempts", 0)}


@node("fill")
async def n_fill(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "open_browser"}
    set_status(state, WS.FILLING_FORM, f"Filling “{state.get('page_heading')}”")
    adapter = adapter_of(state)
    ex = executor_for(state, page)
    fields = fields_from(state)
    answers = answers_from(state)
    warnings = list(state.get("warnings") or [])
    by_ref = {f.ref: f for f in fields}
    for a in answers:  # Workday autofill / parser check: flag values the portal filled differently
        f = by_ref.get(a.ref)
        if f and f.current_value and a.value and a.source in ("profile", "transform", "resume") and \
                re.sub(r"\W", "", f.current_value.lower()) != re.sub(r"\W", "", str(a.value).lower()):
            warnings.append(f"The portal pre-filled “{f.label}” as “{f.current_value}”; replaced with your verified "
                            f"“{a.value}”.")
    results = await adapter.fill_fields(page, ex, fields, answers)
    failed = [r for r in results if not r.ok]
    pi = state.get("page_index", 0)
    uploaded = list(state.get("resume_uploaded_pages") or [])
    if pi not in uploaded and any(f.type == "file" and f.category in (None, "resume") for f in fields):
        if await adapter.upload_resume(page, ex, fields, state.get("resume_path") or "", state.get("resume_sha") or ""):
            uploaded.append(pi)
            emit(state, "resume_uploaded", "Resume uploaded")
    confirmed = set(state.get("confirmed_declarations") or [])
    for d in state.get("declarations") or []:
        if d["page_index"] == pi and not d.get("final") and d["key"] in confirmed and d.get("ref") in by_ref:
            await ex.set_checkbox(by_ref[d["ref"]], "yes", privileged=True)  # you confirmed this declaration
    m = metrics(state)
    m["browser_actions"] += ex.stats.actions
    for r in failed:
        f = by_ref.get(r.ref)
        warnings.append(f"Couldn't fill “{f.label if f else r.ref}”: {r.error}")
    repo.replace_answers(state["application_id"], [
        {"field_ref": k.split(":", 1)[1], "page_index": int(k.split(":", 1)[0]), "label": a.get("label") or "",
         "category": a.get("category"), "value": a.get("value"), "source": a.get("source") or "none",
         "evidence": a.get("evidence"), "sensitive": bool(a.get("sensitive")),
         "review_required": bool(a.get("review_required")), "filled": a.get("status") == "RESOLVED"}
        for k, a in (state.get("all_answers") or {}).items()])
    # Conditional questions may appear after answering: look again (bounded).
    info = await adapter.inspect_fields(page, pi)
    new = [f for f in info["fields"] if f.ref not in by_ref and f.type != "file"]
    attempts = int(state.get("page_attempts", 0)) + 1
    if new and attempts < 3:
        emit(state, "page_filled", f"{len(new)} follow-up question(s) appeared on “{state.get('page_heading')}”",
             "running")
        return {"route": "inspect", "warnings": warnings, "resume_uploaded_pages": uploaded, "metrics": m,
                "page_attempts": attempts}
    return {"route": "validate", "warnings": warnings, "resume_uploaded_pages": uploaded, "metrics": m,
            "page_attempts": attempts}


@node("validate")
async def n_validate(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "open_browser"}
    set_status(state, WS.VALIDATING, f"Checking “{state.get('page_heading')}”")
    adapter = adapter_of(state)
    errors = await adapter.validate_page(page)
    final_decl = {d["label"] for d in state.get("declarations") or [] if d.get("final")}
    errors = [e for e in errors if not any(lbl and lbl in e for lbl in final_decl)]
    if errors:
        if int(state.get("page_attempts", 0)) < 3:
            return {"route": "inspect", "validation_errors": errors, "page_attempts": int(state.get("page_attempts", 0)) + 1}
        set_status(state, WS.WAITING_FOR_USER, "The page still has problems")
        emit(state, "waiting_user", f"“{state.get('page_heading')}” still has {len(errors)} problem(s): fix them in "
                                    "the browser, then press Continue", "waiting", errors=errors[:10])
        return {"route": "ask", "validation_errors": errors, "needs": {
            "type": "errors", "message": "The page still shows problems. Fix them in the browser window (or answer "
            "below), then press Continue.", "errors": errors[:15], "fields": [], "declarations": []}}
    emit(state, "page_filled", f"{state.get('page_heading')} completed", page=state.get("page_index", 0))
    m = metrics(state)
    m["pages"] = max(m["pages"], state.get("page_index", 0) + 1)
    return {"route": "route_page", "validation_errors": [], "metrics": m}


@node("route_page")
async def n_route_page(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "open_browser"}
    adapter = adapter_of(state)
    info = await adapter.inspect_fields(page, state.get("page_index", 0))
    if await adapter.detect_review_page(page, info):
        return {"route": "review"}
    if adapter.next_control(info) is not None:
        ex = executor_for(state, page)
        await adapter.navigate_next(page, ex, info)
        m = metrics(state)
        m["browser_actions"] += ex.stats.actions
        emit(state, "next_page", "Moved to the next page", "done")
        return {"route": "auth", "page_index": state.get("page_index", 0) + 1, "page_attempts": 0, "fields": [],
                "answers": [], "metrics": m}
    m = metrics(state)
    if get_settings().enable_ai_browser_fallback and load_profile().allow_llm_processing:
        ex = executor_for(state, page)
        b = budget_for(state)
        res = await plan_and_act(ex, info, answers_from(state), budget=b, app_id=state["application_id"])
        m = merge_budget(m, b)
        m["browser_actions"] += ex.stats.actions
        if res["acted"] and not res["stopped"]:
            emit(state, "ai_fallback", f"AI planner took {res['acted']} permitted action(s) on an unfamiliar page")
            return {"route": "auth", "metrics": m}
    set_status(state, WS.WAITING_FOR_USER, "Unfamiliar page")
    emit(state, "waiting_user", "This page isn't one I can handle safely. Continue it yourself in the browser, then "
                                "press Continue (assisted manual mode)", "waiting")
    return {"route": "ask", "metrics": m, "needs": {"type": "assist", "message": "I couldn't find a safe Next button or a review "
            "step here. Do this step yourself in the browser, then press Continue. If the next step is the final "
            "submit, you can submit it yourself there.", "fields": [], "declarations": []}}


@node("review")
async def n_review(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "open_browser"}
    snap = build_snapshot(state, page.url)
    h = snapshot_hash(snap)
    if state.get("approval_hash") not in (None, h):
        repo.invalidate_approvals(state["application_id"], "new review snapshot")
    job = job_of(state)
    resume = repo.get_resume_version(rv_id) if (rv_id := state.get("resume_version_id")) else None
    warnings = review_warnings(state)
    if not state.get("resume_uploaded_pages"):
        warnings.append("Check the resume attachment in the portal. No upload was recorded by the assistant.")
    needs = {
        "type": "approval", "snapshot_hash": h, "company": job.get("company"), "title": job.get("title"),
        "current_page": state.get("page_index", 0), "status_url_note": "Your browser window shows the same page.",
        "requisition_id": state.get("requisition_id"), "url": page.url, "destination": snap["destination_domain"],
        "answers": answer_rows(state), "missing": missing_items(state), "warnings": warnings,
        "declarations": [{"key": d["key"], "label": d["label"], "required": d["required"]}
                         for d in state.get("declarations") or [] if d.get("final")],
        "confirmed_declarations": [d["label"] for d in state.get("declarations") or []
                                   if not d.get("final") and d["key"] in set(state.get("confirmed_declarations") or [])],
        "resume": {"id": resume["id"], "file_name": resume["file_name"], "kind": resume["kind"],
                   "sha256": resume["sha256"]} if resume else None,
        "keyword_changes": state.get("tailoring_report"),
    }
    set_status(state, WS.READY_FOR_REVIEW, "Ready for your review")
    emit(state, "waiting_approval", "Waiting for your approval", "waiting")
    return {"route": "approval", "needs": needs, "approval_hash": h, "approval_snapshot": snap}


@node("approval")
async def n_approval(state: ApplicationState) -> dict[str, Any]:
    value = interrupt(state.get("needs") or {"type": "approval"})
    m = metrics(state)
    m["human_interventions"] += 1
    action = (value or {}).get("action") if isinstance(value, dict) else None
    if action == "submit":
        return {"route": "submit", "pending_action": {"action": "submit", "token": value.get("token")}, "metrics": m}
    if action == "edit":
        explicit = dict(state.get("explicit_answers") or {})
        fields = {f.ref: f for f in fields_from(state)}
        for ref, v in (value.get("answers") or {}).items():
            explicit[ref] = str(v)
            if ref in fields:
                explicit[normalize_question(fields[ref].label)] = str(v)
        repo.invalidate_approvals(state["application_id"], "answers edited")
        return {"route": "resolve", "explicit_answers": explicit, "metrics": m, "approval_hash": None}
    if action == "resume":
        return {"route": "swap_resume", "pending_action": value, "metrics": m}
    if action == "recheck":
        repo.invalidate_approvals(state["application_id"], "re-checking the page")
        return {"route": "inspect", "metrics": m, "page_attempts": 0}
    return {"route": "cancel", "metrics": m}


@node("swap_resume")
async def n_swap_resume(state: ApplicationState) -> dict[str, Any]:
    job = job_of(state)
    choice = (state.get("pending_action") or {}).get("choice", "original")
    page = page_of(state)
    fields = fields_from(state)
    if not any(f.type == "file" for f in fields) or page is None:
        w = list(state.get("warnings") or []) + ["Your resume was uploaded on an earlier page, so it can't be "
                                                 "swapped here. Cancel and start again with the other resume."]
        return {"route": "review", "warnings": w}
    if choice == "original":
        v = resume_service.build_original(job)
    else:
        v = resume_service.build_tailored(job, JobAnalysis.model_validate(state.get("analysis") or {}))
    st = {**state, "resume_path": v["file_path"], "resume_sha": v["sha256"]}
    ex = executor_for(st, page)
    await adapter_of(state).upload_resume(page, ex, fields, v["file_path"], v["sha256"])
    repo.invalidate_approvals(state["application_id"], "resume changed")
    repo.update_application(state["application_id"], resume_version_id=v["id"], resume_choice=choice)
    emit(state, "resume_uploaded", f"Resume switched to the {choice} version ({v['file_name']})")
    m = metrics(state)
    m["browser_actions"] += ex.stats.actions
    return {"route": "review", "resume_path": v["file_path"], "resume_sha": v["sha256"], "resume_version_id": v["id"],
            "resume_choice": choice, "tailoring_report": v["report"] if choice == "tailored" else None, "metrics": m}


@node("submit")
async def n_submit(state: ApplicationState) -> dict[str, Any]:
    page = page_of(state)
    if page is None:
        return {"route": "review", "warnings": list(state.get("warnings") or []) +
                ["The browser closed before submission; nothing was submitted."]}
    token = (state.get("pending_action") or {}).get("token") or ""
    set_status(state, WS.SUBMITTING, "Submitting after your approval")
    emit(state, "submitting", "Verifying your approval and submitting", "running")
    adapter = adapter_of(state)
    ex = executor_for(state, page)
    guard = SubmissionGuard(page, adapter, policy_for(state), ex)
    res = await guard.submit(state["application_id"], token, state)
    m = metrics(state)
    m["browser_actions"] += ex.stats.actions
    if res.status == "SUBMITTED":
        emit(state, "submitted", "Application submitted and confirmed by the portal" +
             (f" (reference {res.confirmation_ref})" if res.confirmation_ref else ""))
        return {"route": "finish", "submission_status": "SUBMITTED", "confirmation_ref": res.confirmation_ref,
                "metrics": m, "pending_action": None}
    if res.status == "SUBMISSION_UNVERIFIED":
        emit(state, "submitting", "Submission could not be verified. Check the portal or your email.", "warning")
        return {"route": "finish", "submission_status": "SUBMISSION_UNVERIFIED", "metrics": m, "pending_action": None,
                "error": res.detail}
    if res.status == "REJECTED_BY_PORTAL":
        repo.update_application(state["application_id"], submit_attempted_at=None)  # certainly not submitted
        emit(state, "submitting", "The portal rejected the submission: " + "; ".join(res.errors or [])[:300], "failed")
        return {"route": "inspect", "validation_errors": res.errors or [], "metrics": m, "pending_action": None,
                "page_attempts": 0}
    emit(state, "submitting", f"Not submitted: {res.detail}", "failed")
    return {"route": "review", "warnings": list(state.get("warnings") or []) + [f"Not submitted: {res.detail}"],
            "metrics": m, "pending_action": None}


@node("finish")
async def n_finish(state: ApplicationState) -> dict[str, Any]:
    st = WS.SUBMITTED if state.get("submission_status") == "SUBMITTED" else WS.SUBMISSION_UNVERIFIED
    from backend.database.models import Outcome, utcnow

    extra: dict[str, Any] = {"confirmation_ref": state.get("confirmation_ref"), "metrics": metrics(state)}
    if st == WS.SUBMITTED:
        extra.update(submitted_at=utcnow(), outcome=Outcome.APPLIED)
    set_status(state, st, "Submitted and confirmed" if st == WS.SUBMITTED else
               "Submission could not be verified. Check the portal for confirmation.", **extra)
    emit(state, "tracker", "Application tracker updated")
    return {"route": "end", "needs": None}


@node("cancel")
async def n_cancel(state: ApplicationState) -> dict[str, Any]:
    await manager.close_session(state.get("browser_session_id"))
    repo.invalidate_approvals(state["application_id"], "cancelled")
    set_status(state, WS.CANCELLED, "Cancelled by you", metrics=metrics(state))
    emit(state, "cancelled", "Application cancelled. Nothing was submitted.")
    clear_cancel(state["application_id"])
    return {"route": "end", "needs": None, "browser_session_id": None}


@node("fail")
async def n_fail(state: ApplicationState) -> dict[str, Any]:
    err = state.get("error") or "unknown error"
    app = repo.get_application(state["application_id"])
    if app and app["status"] == WS.SUBMITTING.value:
        set_status(state, WS.SUBMISSION_UNVERIFIED, "The workflow stopped during submission; check the portal "
                                                   "for confirmation", metrics=metrics(state))
        emit(state, "submitting", "Submission could not be verified", "warning")
        return {"route": "end", "needs": None}
    set_status(state, WS.FAILED, f"{err}. Nothing was submitted. You can apply manually from the official link.",
               metrics=metrics(state))
    emit(state, "failed", f"Stopped safely: {err}", "failed")
    return {"route": "end", "needs": None}


@node("end_status")
async def n_end_status(state: ApplicationState) -> dict[str, Any]:
    st = WS(state.get("status") or WS.FAILED.value)
    await manager.close_session(state.get("browser_session_id"))
    set_status(state, st, {"ALREADY_APPLIED": "You have already applied", "JOB_CLOSED": "Job closed"}.get(st.value,
                                                                                                          st.value))
    return {"route": "end", "needs": None}


NODES: dict[str, Node] = {
    "start_check": n_start_check, "analyze": n_analyze, "profile": n_profile, "tailor": n_tailor,
    "open_browser": n_open_browser, "auth": n_auth, "wait_login": n_wait_login, "inspect": n_inspect,
    "resolve": n_resolve, "ask": n_ask, "fill": n_fill, "validate": n_validate, "route_page": n_route_page,
    "review": n_review, "approval": n_approval, "swap_resume": n_swap_resume, "submit": n_submit,
    "finish": n_finish, "cancel": n_cancel, "fail": n_fail, "end_status": n_end_status,
}


def _router(state: ApplicationState) -> str:
    r = state.get("route") or "fail"
    return END if r == "end" else r


def build_graph(checkpointer=None):
    g = StateGraph(ApplicationState)
    for name, fn in NODES.items():
        g.add_node(name, fn)
    g.add_edge(START, "start_check")
    targets = {n: n for n in NODES} | {END: END}
    for name in NODES:
        g.add_conditional_edges(name, _router, targets)
    return g.compile(checkpointer=checkpointer)
