"""Form inspection: turns the live page into structured FormField metadata.

The JavaScript below is fixed, reviewed code that only reads the DOM and tags each control with a
data-mrf-ref attribute. Those refs are the only locators the executor accepts, so an LLM can never
make the browser act on an element the inspector didn't report. Hidden honeypot fields are skipped.
"""
from __future__ import annotations

import re
from typing import Any

from playwright.async_api import Page

from backend.schemas.forms import FieldOption, FormField
from backend.services.normalize import classify

INSPECT_JS = r"""
() => {
  const out = {fields: [], nav: [], errors: [], headings: [], text: ""};
  let n = 0;
  const seenGroups = new Set();
  const vis = (el) => {
    if (!el || !el.isConnected) return false;
    const st = getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    if (r.right < -1000 || r.bottom < -1000 || r.left > 10000) return false;
    let p = el;
    while (p) { if (p.getAttribute && p.getAttribute("aria-hidden") === "true") return false; p = p.parentElement; }
    return true;
  };
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const textOf = (id) => { const e = document.getElementById(id); return e ? clean(e.innerText || e.textContent) : ""; };
  const labelFor = (el) => {
    const lb = el.getAttribute("aria-labelledby");
    if (lb) { const t = lb.split(/\s+/).map(textOf).filter(Boolean).join(" "); if (t) return t; }
    const al = el.getAttribute("aria-label"); if (al && clean(al)) return clean(al);
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && clean(l.innerText)) return clean(l.innerText); }
    const wrap = el.closest("label"); if (wrap && clean(wrap.innerText)) return clean(wrap.innerText);
    const ff = el.closest('[data-automation-id^="formField"], .field, .form-group, .application-question, fieldset, li');
    if (ff) { const l = ff.querySelector("label, legend, .label, .application-label, [data-automation-id='formLabel']"); if (l && clean(l.innerText)) return clean(l.innerText); }
    const prev = el.previousElementSibling; if (prev && /label|span|div|p/i.test(prev.tagName) && clean(prev.innerText).length < 160 && clean(prev.innerText)) return clean(prev.innerText);
    return clean(el.getAttribute("placeholder") || el.getAttribute("title") || el.name || el.id || "");
  };
  const groupLabel = (el) => {
    const fs = el.closest("fieldset"); if (fs) { const lg = fs.querySelector("legend"); if (lg && clean(lg.innerText)) return clean(lg.innerText); }
    const rg = el.closest('[role="radiogroup"], [role="group"]');
    if (rg) { const t = rg.getAttribute("aria-labelledby"); if (t) { const s = t.split(/\s+/).map(textOf).join(" "); if (s) return s; } const a = rg.getAttribute("aria-label"); if (a) return clean(a); }
    const ff = el.closest('[data-automation-id^="formField"], .field, .form-group, .application-question, li');
    if (ff) { const l = ff.querySelector("label:not(:has(input)), legend, .label, .application-label, [data-automation-id='formLabel']"); if (l && clean(l.innerText)) return clean(l.innerText); }
    return labelFor(el);
  };
  const required = (el, label) => el.required || el.getAttribute("aria-required") === "true" || /[*✱]\s*$|\*\s*\(|^\*/.test(label || "") || !!(el.closest('[data-automation-id^="formField"]') && el.closest('[data-automation-id^="formField"]').querySelector('[aria-required="true"], abbr[title="required"]'));
  const honeypot = (el) => {
    const nm = ((el.name || "") + " " + (el.id || "") + " " + (el.className || "")).toLowerCase();
    if (/honeypot|hp_|bot[-_]?trap|leave.?(this|blank)|do.?not.?fill/.test(nm)) return true;
    if (el.tabIndex === -1 && el.getAttribute("autocomplete") === "off" && !vis(el)) return true;
    return false;
  };
  const section = (el) => {
    const p = el.closest('[data-mrf-section], [data-automation-id$="Panel"], [role="group"][aria-labelledby], fieldset, section');
    if (!p) return null;
    const h = p.getAttribute("data-mrf-section") || (p.getAttribute("aria-labelledby") ? p.getAttribute("aria-labelledby").split(/\s+/).map(textOf).join(" ") : "") || (p.querySelector("h2,h3,h4,legend") ? clean(p.querySelector("h2,h3,h4,legend").innerText) : "");
    return h || null;
  };
  const tag = (el) => { if (!el.getAttribute("data-mrf-ref")) el.setAttribute("data-mrf-ref", "f" + (++n) + "-" + Math.random().toString(36).slice(2, 6)); return el.getAttribute("data-mrf-ref"); };
  const ctrls = document.querySelectorAll('input, textarea, select, [role="combobox"], button[aria-haspopup="listbox"], [role="listbox"][aria-multiselectable="true"]');
  for (const el of ctrls) {
    const t = (el.getAttribute("type") || el.tagName).toLowerCase();
    if (["hidden", "submit", "button", "reset", "image", "search"].includes(t) && el.tagName !== "BUTTON") continue;
    if (el.tagName === "BUTTON" && el.getAttribute("aria-haspopup") !== "listbox") continue;
    if (el.disabled || el.readOnly && t !== "file") continue;
    if (honeypot(el)) continue;
    const isFile = t === "file";
    if (!isFile && !vis(el)) continue;
    if (el.closest('[role="listbox"]') && el.getAttribute("role") !== "listbox") continue;
    let type = "text";
    if (el.tagName === "TEXTAREA") type = "textarea";
    else if (el.tagName === "SELECT") type = el.multiple ? "multiselect" : "select";
    else if (el.tagName === "BUTTON" || el.getAttribute("role") === "combobox") type = "combobox";
    else if (el.getAttribute("role") === "listbox") type = "multiselect";
    else if (["email", "tel", "number", "date", "radio", "checkbox", "file", "url", "password"].includes(t)) type = t;
    else if (t === "month") type = "date";
    if (type === "radio" || (type === "checkbox" && el.name && document.querySelectorAll('input[type="checkbox"][name="' + CSS.escape(el.name) + '"]').length > 1)) {
      const key = type + ":" + (el.name || el.id);
      if (seenGroups.has(key)) continue;
      seenGroups.add(key);
      const members = el.name ? [...document.querySelectorAll('input[type="' + type + '"][name="' + CSS.escape(el.name) + '"]')].filter(vis) : [el];
      const label = groupLabel(el);
      out.fields.push({ref: tag(el), label, type, required: members.some(m => required(m, label)) || /\*/.test(label),
        options: members.map(m => ({label: labelFor(m), value: m.value, ref: tag(m)})),
        current_value: members.filter(m => m.checked).map(m => labelFor(m)).join(", ") || null,
        name: el.name || null, automation_id: el.getAttribute("data-automation-id"), section: section(el),
        group_refs: members.map(m => tag(m))});
      continue;
    }
    const label = type === "combobox" ? (el.getAttribute("aria-labelledby") || el.getAttribute("aria-label") ? labelFor(el) : groupLabel(el)) : labelFor(el);
    let options = [];
    if (el.tagName === "SELECT") options = [...el.options].map(o => ({label: clean(o.textContent), value: o.value}));
    let current = null;
    if (type === "checkbox") current = el.checked ? "checked" : null;
    else if (el.tagName === "SELECT") current = el.selectedIndex > 0 || (el.value && el.selectedIndex >= 0 && el.options[el.selectedIndex].value) ? clean(el.options[el.selectedIndex].textContent) : null;
    else if (type === "combobox" && el.tagName === "BUTTON") { const v = clean(el.innerText); current = v && !/^select one$|^select$|^choose/i.test(v) ? v : null; }
    else if (type === "file") current = el.files && el.files.length ? el.files[0].name : null;
    else if (type !== "password" && el.getAttribute("autocomplete") !== "one-time-code") current = el.value || null;
    out.fields.push({ref: tag(el), label, type, required: required(el, label), options, current_value: current,
      name: el.name || null, placeholder: el.getAttribute("placeholder"), automation_id: el.getAttribute("data-automation-id"),
      autocomplete: el.getAttribute("autocomplete"),
      section: section(el), accept: el.getAttribute("accept"),
      container: (el.closest('[data-automation-id^="formField-"]') || {getAttribute: () => null}).getAttribute("data-automation-id")});
  }
  for (const b of document.querySelectorAll('button, input[type="submit"], input[type="button"], a[role="button"], [role="button"]')) {
    if (!vis(b) || b.getAttribute("aria-haspopup") === "listbox") continue;
    const text = clean(b.innerText || b.value || b.getAttribute("aria-label"));
    if (!text) continue;
    out.nav.push({ref: tag(b), text, type: (b.type || "").toLowerCase(), automation_id: b.getAttribute("data-automation-id"),
      in_form: !!b.form || !!b.closest("form"), disabled: !!b.disabled || b.getAttribute("aria-disabled") === "true"});
  }
  for (const e of document.querySelectorAll('[role="alert"], .error, .errors, .field-error, .invalid-feedback, [data-automation-id="errorMessage"], [aria-invalid="true"] + .error-message')) {
    if (vis(e) && clean(e.innerText)) out.errors.push(clean(e.innerText).slice(0, 300));
  }
  for (const h of document.querySelectorAll("h1, h2, h3, [data-automation-id='progressBarActiveStep']")) if (vis(h)) out.headings.push(clean(h.innerText).slice(0, 120));
  out.text = clean(document.body ? document.body.innerText : "").slice(0, 4000);
  out.has_captcha = !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], .g-recaptcha, .h-captcha, [data-sitekey], iframe[src*="challenges.cloudflare.com"], #cf-challenge-running');
  out.has_password = [...document.querySelectorAll('input[type="password"]')].some(vis);
  return out;
}
"""

CLEAN_LABEL = re.compile(r"\s*[*✱]+\s*$|\(required\)|\brequired\b", re.I)


def clean_label(label: str) -> str:
    return re.sub(r"\s+", " ", CLEAN_LABEL.sub("", label or "")).strip(" :*✱")


async def inspect_page(page: Page, page_index: int = 0) -> dict[str, Any]:
    """Return {'fields': [FormField], 'nav': [...], 'errors': [...], 'headings': [...], 'text': str, ...}."""
    raw = await page.evaluate(INSPECT_JS)
    fields: list[FormField] = []
    for f in raw["fields"]:
        label = clean_label(f.get("label") or "")
        category, sensitivity = classify(label, f.get("name") or f.get("automation_id"), f["type"])
        if f.get("autocomplete") == "one-time-code":
            category, sensitivity = "otp", "credential"
        credential = sensitivity == "credential"
        opts = [FieldOption(label=clean_label(o.get("label") or ""), value=o.get("value")) for o in f.get("options", [])
                if (o.get("label") or "").strip()]
        fields.append(FormField(ref=f["ref"], label=label or (f.get("name") or "Unlabelled field"), type=f["type"],
                                required=bool(f.get("required")), options=opts,
                                category=category if credential else None, sensitivity="credential" if credential else "normal",
                                current_value=None if credential else f.get("current_value"),
                                name=f.get("name"), placeholder=f.get("placeholder"),
                                automation_id=f.get("automation_id"), section=f.get("section"),
                                page_index=page_index, group_refs=f.get("group_refs") or [], accept=f.get("accept"),
                                container=f.get("container")))
    raw["fields"] = fields
    return raw
