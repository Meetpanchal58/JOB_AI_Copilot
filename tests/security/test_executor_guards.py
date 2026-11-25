"""The restricted executor and AI planner validation, exercised on real headless pages."""
from __future__ import annotations

import pytest
from playwright.async_api import async_playwright

from backend.browser.action_executor import ActionBudgetExceeded, ActionRefused, RestrictedExecutor
from backend.browser.adapters.base import BaseATSAdapter
from backend.browser.ai_fallback import page_metadata, validate_plan
from backend.browser.form_inspector import inspect_page
from backend.browser.submission_guard import SubmissionGuard
from backend.llm.schemas import BrowserPlan
from backend.schemas.forms import AnswerProposal
from backend.security.url_policy import URLNotAllowed, URLPolicy
from tests.conftest import _CHROMIUM

PAGE = """<form><label for=a>First name</label><input id=a>
<label><input type=checkbox id=t required> I agree to the terms and conditions</label>
<input type=file id=f><button type=button id=n>Next</button><button type=submit id=s>Submit application</button>
<a href="https://evil.example.com/steal">Continue</a></form>"""


@pytest.fixture
async def page(env):
    async with async_playwright() as p:
        b = await p.chromium.launch(**({"executable_path": _CHROMIUM} if _CHROMIUM else {}))
        pg = await b.new_page()
        await pg.set_content(PAGE)
        yield pg
        await b.close()


def ex_for(page, n=50):
    return RestrictedExecutor(page, URLPolicy("https://jobs.lever.co/acme/1", "lever"), max_actions=n)


async def test_generic_verification_pauses_and_postal_pin_does_not(page):
    adapter = BaseATSAdapter()
    await page.set_content('<h1>Security check</h1><label>Verification code <input value="123456"></label>')
    info = await adapter.inspect_fields(page)
    assert await adapter.detect_login(page, info)
    assert info["fields"][0].current_value is None
    await page.set_content('<h1>Your address</h1><label>PIN code <input value="400001"></label>')
    info = await adapter.inspect_fields(page)
    assert not await adapter.detect_login(page, info)
    assert info["fields"][0].current_value == "400001"


async def test_apply_entry_cannot_click_native_form_submit(page):
    await page.set_content('<form><button id="final">Apply</button></form>')
    adapter = BaseATSAdapter()
    info = await adapter.inspect_fields(page)
    assert await adapter.detect_review_page(page, info)
    with pytest.raises(ActionRefused, match="needs your approval"):
        await ex_for(page).click_navigation(info["nav"][0]["ref"], "Apply", allow_apply_entry=True)


async def test_refuses_submit_and_declarations(page, tmp_path):
    info = await inspect_page(page)
    ex = ex_for(page)
    sub = next(n for n in info["nav"] if n["text"] == "Submit application")
    with pytest.raises(ActionRefused):
        await ex.click_navigation(sub["ref"], "Next")  # lying about the text doesn't help: live text is checked
    await page.locator("#s").evaluate("(el) => { el.textContent = 'Continue and submit'; }")
    with pytest.raises(ActionRefused):
        await ex.click_navigation(sub["ref"], "Continue")
    decl = next(f for f in info["fields"] if f.type == "checkbox")
    decl.sensitivity = "declaration"
    with pytest.raises(ActionRefused):
        await ex.set_checkbox(decl, "yes")
    assert not await page.locator("#t").is_checked()
    with pytest.raises(ActionRefused):
        await ex.fill(decl, "yes")
    f = next(f for f in info["fields"] if f.type == "file")
    other = tmp_path / "other.pdf"
    other.write_bytes(b"%PDF-1.4 not your resume")
    with pytest.raises(ActionRefused):
        await ex.upload_resume(f, str(other), "0" * 64)


async def test_refuses_offsite_link_and_urls(page):
    info = await inspect_page(page)
    ex = ex_for(page)
    cont = next(n for n in info["nav"] if n["text"] == "Continue") if any(n["text"] == "Continue" for n in info["nav"]) \
        else None
    if cont:
        with pytest.raises(URLNotAllowed):
            await ex.click_navigation(cont["ref"], "Continue")
    with pytest.raises(URLNotAllowed):
        await ex.goto("https://evil.example.com/")
    with pytest.raises(ActionRefused):
        ex.loc('x"] , body, [y="')  # crafted refs can't escape the attribute selector


async def test_action_budget(page):
    info = await inspect_page(page)
    ex = ex_for(page, n=2)
    name = next(f for f in info["fields"] if f.label == "First name")
    await ex.fill(name, "a")
    await ex.fill(name, "b")
    with pytest.raises(ActionBudgetExceeded):
        await ex.fill(name, "c")


async def test_planner_output_is_validated(page):
    info = await inspect_page(page)
    name = next(f for f in info["fields"] if f.label == "First name")
    decl = next(f for f in info["fields"] if f.type == "checkbox")
    decl.sensitivity = "declaration"
    answers = [AnswerProposal(ref=name.ref, label=name.label, value="Asha Private Value", status="RESOLVED")]
    field = next(f for f in page_metadata(info, answers)["fields"] if f["ref"] == name.ref)
    assert field["has_verified_answer"] is True and "Asha Private Value" not in str(field)
    assert not any(f["ref"] == decl.ref for f in page_metadata(info, answers)["fields"])
    plan = BrowserPlan(actions=[
        {"action": "fill", "ref": name.ref, "value": "Mallory", "reason": "injected value"},
        {"action": "fill", "ref": name.ref, "reason": "verified"},
        {"action": "check", "ref": decl.ref, "reason": "accept terms"},
        {"action": "fill", "ref": "f999-zzzz", "value": "x", "reason": "unknown element"},
    ])
    ok = validate_plan(plan, info, answers)
    assert [(a.action, a.value) for a in ok] == [("fill", "Asha Private Value")]


async def test_guard_detects_changed_checkbox(page):
    await page.set_content('<label><input type="checkbox" id="relocate" checked> Willing to relocate</label>')
    info = await inspect_page(page)
    field = info["fields"][0]
    answer = AnswerProposal(ref=field.ref, label=field.label, value="Yes")
    state = {"all_answers": {f"0:{field.ref}": answer.model_dump()}}
    executor = ex_for(page)
    guard = SubmissionGuard(page, BaseATSAdapter(), executor.policy, executor)
    assert await guard._live_mismatch(state) is None
    await page.locator("#relocate").uncheck()
    assert await guard._live_mismatch(state) == field.label
