"""AI fallback for unfamiliar pages: an LLM plans, the RestrictedExecutor acts.

The planner sees structured page metadata and which fields have a verified answer. It returns a short list
of typed actions. Every action is validated before execution:
  - refs must be ones the inspector reported on this page,
  - the executor gets fill/select values from the resolver locally,
  - declarations, credentials and sensitive fields are excluded from planning,
  - click_navigation only on a Next/Continue control (submit-like controls are refused by the executor),
  - no free-form JavaScript, URLs, file paths or keystrokes exist in the schema at all.

About Browser Use: its autonomous agent can click any element and type anywhere, so it cannot enforce
"never submit / never accept declarations / never upload other files". This project therefore uses
this planner instead of Browser Use's agent loop. If you install browser-use, it is only used to
render a page summary for the planner (see docs/ARCHITECTURE.md), never to act.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from backend.agents import prompts
from backend.browser.action_executor import ActionRefused, RestrictedExecutor
from backend.llm.provider import Budget, LLMBudgetExceeded, LLMUnavailable, get_provider
from backend.llm.schemas import BrowserAction, BrowserPlan
from backend.schemas.forms import AnswerProposal, FormField
from backend.security.redact import redact

log = logging.getLogger(__name__)


def _eligible(field: FormField) -> bool:
    return field.sensitivity == "normal" and field.type not in ("file", "password")


def _verified(answers: list[AnswerProposal]) -> dict[str, str]:
    return {a.ref: a.value for a in answers if a.status == "RESOLVED" and a.value is not None and not a.sensitive}


def page_metadata(info: dict[str, Any], answers: list[AnswerProposal]) -> dict[str, Any]:
    verified = _verified(answers)
    return {
        "fields": [{"ref": f.ref, "label": redact(f.label), "type": f.type, "required": f.required,
                    "has_value": bool(f.current_value), "has_verified_answer": f.ref in verified}
                   for f in info["fields"] if _eligible(f)][:60],
        "nav_controls": [{"ref": n["ref"], "text": redact(n["text"])} for n in info.get("nav", [])][:30],
        "error_count": len(info.get("errors", [])),
    }


def validate_plan(plan: BrowserPlan, info: dict[str, Any], answers: list[AnswerProposal]) -> list[BrowserAction]:
    fields: dict[str, FormField] = {f.ref: f for f in info["fields"]}
    nav = {n["ref"]: n for n in info.get("nav", [])}
    verified = _verified(answers)
    ok: list[BrowserAction] = []
    for a in plan.actions:
        if a.action == "stop":
            ok.append(a)
            break
        if a.action in ("scroll", "wait"):
            ok.append(a)
            continue
        if a.action == "click_navigation":
            if a.ref in nav:
                ok.append(a)
            continue
        f = fields.get(a.ref or "")
        if f is None or not _eligible(f):
            continue
        if a.action in ("fill", "select"):
            value = verified.get(f.ref)
            if value is not None and a.value in (None, value):
                ok.append(a.model_copy(update={"value": value}))
    return ok


async def plan_and_act(ex: RestrictedExecutor, info: dict[str, Any], answers: list[AnswerProposal], *,
                       budget: Budget | None = None, app_id: int | None = None) -> dict[str, Any]:
    """Returns {'acted': n, 'stopped': bool, 'page_kind': str, 'notes': str|None, 'refused': [...]}."""
    p = get_provider()
    if not p.available():
        return {"acted": 0, "stopped": True, "page_kind": "unknown", "notes": "AI fallback needs an LLM",
                "refused": []}
    try:
        plan = await asyncio.to_thread(
            p.structured, BrowserPlan, prompts.BROWSER_PLANNER,
            prompts.untrusted(json.dumps(page_metadata(info, answers), ensure_ascii=False), 12000),
            purpose="browser_planner", prompt_version=prompts.BROWSER_PLANNER_V, budget=budget, app_id=app_id,
        )
    except (LLMUnavailable, LLMBudgetExceeded, ValueError) as e:
        return {"acted": 0, "stopped": True, "page_kind": "unknown", "notes": str(e), "refused": []}
    except Exception as e:
        return {"acted": 0, "stopped": True, "page_kind": "unknown", "notes": type(e).__name__, "refused": []}
    actions = validate_plan(plan, info, answers)
    fields = {f.ref: f for f in info["fields"]}
    nav = {n["ref"]: n for n in info.get("nav", [])}
    acted, refused, stopped = 0, [], False
    for a in actions:
        try:
            if a.action == "stop":
                stopped = True
                break
            if a.action == "scroll":
                await ex.scroll()
            elif a.action == "wait":
                await ex.wait(800)
            elif a.action == "click_navigation":
                await ex.click_navigation(a.ref or "", nav[a.ref or ""]["text"])
            elif a.action in ("fill", "select"):
                await ex.fill(fields[a.ref or ""], str(a.value))
            acted += 1
        except ActionRefused as e:
            refused.append(str(e))
        except Exception as e:
            refused.append(f"{type(e).__name__}")
    dropped = len(plan.actions) - len(actions)
    if dropped:
        refused.append(f"{dropped} proposed action(s) failed validation and were not run")
    return {"acted": acted, "stopped": stopped, "page_kind": plan.page_kind, "notes": plan.notes, "refused": refused}
