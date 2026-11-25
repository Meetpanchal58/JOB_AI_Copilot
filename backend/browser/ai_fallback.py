"""AI fallback for unfamiliar pages: an LLM plans, the RestrictedExecutor acts.

The planner sees only structured page metadata (field labels, types, options, navigation control texts,
headings) and the answers the resolver already verified. It returns a BrowserPlan: a short list of
typed actions. Every action is validated before execution:
  - refs must be ones the inspector reported on this page,
  - fill/select values must equal a verified answer for that ref,
  - check/uncheck never applies to declarations or credentials,
  - click_navigation only on a Next/Continue control (submit-like controls are refused by the executor),
  - no free-form JavaScript, URLs, file paths or keystrokes exist in the schema at all.

About Browser Use: its autonomous agent can click any element and type anywhere, so it cannot enforce
"never submit / never accept declarations / never upload other files". This project therefore uses
this planner instead of Browser Use's agent loop. If you install browser-use, it is only used to
render a page summary for the planner (see docs/ARCHITECTURE.md), never to act.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from backend.agents import prompts
from backend.browser.action_executor import ActionRefused, RestrictedExecutor
from backend.llm.provider import Budget, LLMBudgetExceeded, LLMUnavailable, get_provider
from backend.llm.schemas import BrowserAction, BrowserPlan
from backend.schemas.forms import AnswerProposal, FormField

log = logging.getLogger(__name__)


def page_metadata(info: dict[str, Any], answers: list[AnswerProposal]) -> dict[str, Any]:
    verified = {a.ref: a.value for a in answers if a.status == "RESOLVED" and a.value is not None}
    return {
        "headings": info.get("headings", [])[:10],
        "fields": [{"ref": f.ref, "label": f.label, "type": f.type, "required": f.required,
                    "options": [o.label for o in f.options][:20], "has_value": bool(f.current_value),
                    "verified_answer": verified.get(f.ref)} for f in info["fields"]
                   if f.sensitivity not in ("credential",)][:60],
        "nav_controls": [{"ref": n["ref"], "text": n["text"]} for n in info.get("nav", [])][:30],
        "errors": info.get("errors", [])[:10],
    }


def validate_plan(plan: BrowserPlan, info: dict[str, Any], answers: list[AnswerProposal]) -> list[BrowserAction]:
    fields: dict[str, FormField] = {f.ref: f for f in info["fields"]}
    nav = {n["ref"]: n for n in info.get("nav", [])}
    verified = {a.ref: a.value for a in answers if a.status == "RESOLVED" and a.value is not None}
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
        if f is None or f.sensitivity in ("declaration", "credential"):
            continue
        if a.action in ("fill", "select"):
            if a.ref in verified and str(a.value) == str(verified[a.ref]):
                ok.append(a)
        elif a.action in ("check", "uncheck") and f.type == "checkbox" and a.ref in verified:
            ok.append(a)
    return ok


async def plan_and_act(ex: RestrictedExecutor, info: dict[str, Any], answers: list[AnswerProposal], *,
                       budget: Budget | None = None, app_id: int | None = None) -> dict[str, Any]:
    """Returns {'acted': n, 'stopped': bool, 'page_kind': str, 'notes': str|None, 'refused': [...]}."""
    p = get_provider()
    if not p.available():
        return {"acted": 0, "stopped": True, "page_kind": "unknown", "notes": "AI fallback needs an LLM",
                "refused": []}
    try:
        plan = p.structured(BrowserPlan, prompts.BROWSER_PLANNER,
                            prompts.untrusted(json.dumps(page_metadata(info, answers), ensure_ascii=False), 12000),
                            purpose="browser_planner", prompt_version=prompts.BROWSER_PLANNER_V, budget=budget,
                            app_id=app_id)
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
            elif a.action in ("check", "uncheck"):
                await ex.set_checkbox(fields[a.ref or ""], "yes" if a.action == "check" else "no")
            acted += 1
        except ActionRefused as e:
            refused.append(str(e))
        except Exception as e:
            refused.append(f"{type(e).__name__}")
    dropped = len(plan.actions) - len(actions)
    if dropped:
        refused.append(f"{dropped} proposed action(s) failed validation and were not run")
    return {"acted": acted, "stopped": stopped, "page_kind": plan.page_kind, "notes": plan.notes, "refused": refused}
