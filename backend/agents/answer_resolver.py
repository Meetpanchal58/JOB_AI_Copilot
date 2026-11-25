"""Resolve form answers in a fixed priority order:

  explicit answer you gave for this application
  -> verified applicant profile
  -> verified base resume
  -> approved contextual answer memory
  -> deterministic transformation (dates, phone, currency units, experience bands)
  -> approved yes/no answer to an equivalent question (LLM matches the wording)
  -> LLM proposal (validated, flagged for review, never for sensitive or legal questions)
  -> ask you

Nothing is guessed: if a value can't be matched to the form's options exactly, the field goes to you.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

from backend.agents import prompts
from backend.database import repositories as repo
from backend.llm.provider import Budget, LLMBudgetExceeded, LLMUnavailable, get_provider
from backend.llm.schemas import AnswerBatch, FieldClassificationBatch, SavedQuestionBatch
from backend.schemas.forms import AnswerProposal, FormField
from backend.schemas.profile import ApplicantProfile
from backend.security.redact import redact
from backend.services import answer_memory
from backend.services.applicant_profile import redacted_profile_for_llm
from backend.services.normalize import (
    CATEGORY_RULES,
    classify,
    detect_money_unit,
    match_option,
    money_to_units,
    normalize_phone,
    normalize_question,
    years_for_field,
    yes_no,
)

log = logging.getLogger(__name__)

CHOICE_TYPES = {"select", "radio", "combobox", "multiselect", "checkbox"}
NEVER_LLM = {"declaration", "password", "otp", "gender", "ethnicity", "disability", "veteran", "religion",
             "marital_status", "date_of_birth", "nationality", "national_id", "criminal", "salary_current",
             "salary_expected", "notice_period", "start_date"}


def _ans(f: FormField, value: str | None, source: str, evidence: str | None = None, *, review: bool = False,
         sensitive: bool = False) -> AnswerProposal:
    return AnswerProposal(ref=f.ref, label=f.label, category=f.category, value=value, status="RESOLVED",
                          source=source, evidence=evidence, review_required=review, sensitive=sensitive)  # type: ignore[arg-type]


def _need(f: FormField, reason: str, sensitive: bool = False) -> AnswerProposal:
    if not f.required and f.type not in ("file",):
        return AnswerProposal(ref=f.ref, label=f.label, category=f.category, status="SKIP", reason=reason,
                              sensitive=sensitive)
    return AnswerProposal(ref=f.ref, label=f.label, category=f.category, status="HUMAN_INPUT_REQUIRED",
                          reason=reason, sensitive=sensitive)


def _fit(f: FormField, raw: str | None, source: str, evidence: str | None, *, review: bool = False,
         sensitive: bool = False) -> AnswerProposal | None:
    """Fit a raw value to the field (option matching for choice fields). None if it doesn't fit."""
    if raw is None or str(raw).strip() == "":
        return None
    raw = str(raw)
    if f.type in CHOICE_TYPES and f.options:
        opt = match_option(raw, f.options)
        if opt is None:
            return None
        return _ans(f, opt, source, evidence, review=review, sensitive=sensitive)
    if f.type == "checkbox" and not f.options:
        return None  # single checkboxes are only ticked from an explicit answer
    if f.type == "number":
        m = re.search(r"-?\d+(?:\.\d+)?", raw)
        if not m:
            return None
        raw = m.group(0)
    return _ans(f, raw, source, evidence, review=review, sensitive=sensitive)


class Context:
    def __init__(self, profile: ApplicantProfile, resume: dict[str, Any] | None, job: dict[str, Any],
                 explicit: dict[str, str] | None = None):
        self.p, self.resume, self.job = profile, resume or {}, job
        self.explicit = explicit or {}
        self.company = str(job.get("company") or "")
        self.title = str(job.get("title") or "")
        self.country = profile.country or "India"


def from_profile(f: FormField, ctx: Context) -> AnswerProposal | None:
    p, cat = ctx.p, f.category
    simple = {"first_name": p.first_name, "last_name": p.last_name, "middle_name": p.middle_name,
              "preferred_name": p.preferred_name or p.first_name, "full_name": p.full_name(), "email": p.email,
              "address_line1": p.address_line1, "address_line2": p.address_line2, "postal_code": p.postal_code,
              "city": p.city, "state": p.state, "country": p.country, "linkedin": p.linkedin, "github": p.github,
              "portfolio": p.portfolio or p.github, "current_employer": p.current_employer,
              "current_title": p.current_title}
    if cat in simple:
        return _fit(f, simple[cat], "profile", f"applicant_profile.{cat}")
    if cat == "phone":
        if not p.phone:
            return None
        want = "e164" if re.search(r"with country code|international|\+", f.label + (f.placeholder or ""), re.I) else \
            "national"
        return _fit(f, normalize_phone(p.phone, p.phone_country_code, want), "transform", "applicant_profile.phone")
    if cat == "phone_country_code":
        if not p.phone_country_code:
            return None
        cc = p.phone_country_code
        if f.options:
            hits = [o.label for o in f.options if cc in o.label or (o.value or "") == cc]
            if p.country:
                hits = [h for h in hits if p.country.lower() in h.lower()] or hits
            if len(hits) == 1:
                return _ans(f, hits[0], "profile", "applicant_profile.phone_country_code")
            return None
        return _ans(f, cc, "profile", "applicant_profile.phone_country_code")
    if cat == "phone_type":
        return _fit(f, "Mobile", "default", "phone in profile is a mobile number", review=False)
    if cat == "preferred_location":
        locs = p.preferences.preferred_locations
        if not locs:
            return None
        if f.type in CHOICE_TYPES and f.options:
            for loc in locs:  # first preference that the form offers
                got = _fit(f, loc, "profile", "preferences.preferred_locations")
                if got:
                    return got
            return None
        return _ans(f, ", ".join(locs), "profile", "preferences.preferred_locations")
    if cat == "current_location":
        if p.city:
            return _fit(f, f"{p.city}, {p.country}" if p.country and f.type not in CHOICE_TYPES else p.city,
                        "profile", "applicant_profile.city")
        return None
    if cat == "years_experience":
        yrs = p.total_experience_years()
        if yrs is None:
            return None
        return _fit(f, years_for_field(yrs, f.label, f.options), "transform",
                    f"{yrs} years from verified employment dates")
    if cat in ("salary_current", "salary_expected"):
        amount = p.compensation.current_ctc_annual if cat == "salary_current" else p.compensation.expected_ctc_annual
        if amount is None:
            if cat == "salary_expected" and p.compensation.expected_ctc_note and f.type in ("text", "textarea"):
                return _ans(f, p.compensation.expected_ctc_note, "profile", "applicant_profile.compensation",
                            review=True)
            return None
        unit = detect_money_unit(f.label + " " + (f.placeholder or ""))
        return _fit(f, money_to_units(amount, unit), "transform", f"applicant_profile.compensation ({unit})",
                    review=True)
    if cat == "notice_period":
        days = p.preferences.notice_period_days
        if days is None:
            return None
        if f.options:
            label = _notice_option(days, [o.label for o in f.options])
            return _ans(f, label, "profile", "applicant_profile.preferences.notice_period_days", review=True) \
                if label else None
        txt = "Immediate" if days == 0 else f"{days} days"
        if f.type == "number":
            txt = str(days)
        return _ans(f, txt, "profile", "applicant_profile.preferences.notice_period_days", review=True)
    if cat == "start_date":
        return _fit(f, p.preferences.earliest_start_date, "profile", "applicant_profile.preferences", review=True)
    if cat in ("reason_for_change", "hiring_team_message") and f.type in ("text", "textarea"):
        value = getattr(p.preferences, cat)
        return _fit(f, value, "profile", f"preferences.{cat}", review=True)
    if cat == "work_authorization":
        wa = p.work_authorization
        country = _job_country(ctx.job) or "India"
        val = wa.authorized if country.lower() == (wa.country or "").lower() else wa.other_countries.get(country)
        return _fit(f, yes_no(val), "profile", f"work_authorization ({country})")
    if cat == "sponsorship":
        country = _job_country(ctx.job) or "India"
        if country.lower() != (p.work_authorization.country or "").lower():
            return None
        return _fit(f, yes_no(p.work_authorization.requires_sponsorship), "profile", "work_authorization")
    if cat == "relocation":
        value = yes_no(p.preferences.open_to_relocation)
        if value is not None and f.type == "checkbox" and not f.options and re.fullmatch(
            r"(?:(?:are you|i am) )?(?:willing|open) to relocate",
            normalize_question(f.label),
        ):
            return _ans(f, value, "profile", "preferences.open_to_relocation", review=True)
        return _fit(f, value, "profile", "preferences.open_to_relocation")
    if cat == "work_mode":
        if p.preferences.work_mode and f.type in CHOICE_TYPES:
            return _fit(f, p.preferences.work_mode, "profile", "preferences.work_mode")
        return None
    if cat == "previously_employed":
        if not p.employment:
            return None
        worked = any(_same_company(e.employer, ctx.company) for e in p.employment)
        return _fit(f, "Yes" if worked else "No", "profile", "verified employment history", review=not worked)
    if cat == "source":
        return _fit(f, p.preferences.how_did_you_hear, "profile", "preferences.how_did_you_hear")
    if cat in ("gender", "ethnicity", "disability", "veteran", "religion", "marital_status", "date_of_birth",
               "nationality", "national_id", "criminal"):
        saved = p.sensitive_answers.get(cat)
        return _fit(f, saved, "profile", "your saved answer", review=True, sensitive=True) if saved else None
    return None


def _notice_option(days: int, labels: list[str]) -> str | None:
    best = None
    for lab in labels:
        t = lab.lower()
        if days == 0 and re.search(r"immediate", t):
            return lab
        nums = [int(n) for n in re.findall(r"\d+", t)]
        if "month" in t:
            nums = [n * 30 for n in nums]
        if len(nums) == 1 and nums[0] == days:
            return lab
        if len(nums) == 2 and nums[0] <= days <= nums[1]:
            best = best or lab
        if len(nums) == 1 and re.search(r"(more than|over|above|\+)", t) and days > nums[0]:
            best = best or lab
        if len(nums) == 1 and re.search(r"(less than|under|within|upto|up to)", t) and days <= nums[0]:
            best = best or lab
    return best


def _same_company(a: str, b: str) -> bool:
    na, nb = re.sub(r"[^a-z0-9]", "", a.lower()), re.sub(r"[^a-z0-9]", "", b.lower())
    return bool(na and nb) and (na in nb or nb in na)


def _job_country(job: dict[str, Any]) -> str | None:
    loc = str(job.get("location") or "") + " " + str(job.get("city") or "")
    if re.search(r"india|mumbai|pune|bengaluru|bangalore|gurugram|gurgaon|noida|delhi|hyderabad|chennai", loc, re.I):
        return "India"
    return None


def from_sections(f: FormField, ctx: Context) -> AnswerProposal | None:
    """Repeating Work Experience / Education sections, matched to your verified history by position."""
    cat = f.category or ""
    if not (cat.startswith("work_") or cat.startswith("edu_")):
        return None
    m = re.search(r"(\d+)", f.section or "")
    i = int(m.group(1)) - 1 if m else 0
    if cat.startswith("work_"):
        if i >= len(ctx.p.employment):
            return None
        e = ctx.p.employment[i]
        ev = f"employment[{i}] ({e.employer})"
        y, mo = e.start.split("-")
        values = {"work_title": e.title, "work_company": e.employer, "work_location": e.city,
                  "work_current": "Yes" if e.current else None,
                  "work_start_month": mo, "work_start_year": y, "work_start_date": f"{mo}/{y}"}
        if e.end:
            ey, em = e.end.split("-")
            values.update({"work_end_month": em, "work_end_year": ey, "work_end_date": f"{em}/{ey}"})
        if cat == "work_current":
            if not e.current:
                return AnswerProposal(ref=f.ref, label=f.label, category=cat, status="SKIP", reason="not current")
            return _ans(f, "Yes", "profile", ev)
        if cat.startswith("work_end") and e.current:
            return AnswerProposal(ref=f.ref, label=f.label, category=cat, status="SKIP", reason="current job")
        return _fit(f, values.get(cat), "profile", ev)
    if i >= len(ctx.p.education):
        return None
    ed = ctx.p.education[i]
    field_of_study = ed.field_of_study or (ed.degree.split(",", 1)[1].strip() if "," in ed.degree else None)
    values = {"edu_school": ed.institution, "edu_degree": ed.degree.split(",")[0].strip(),
              "edu_field": field_of_study, "edu_grade": ed.grade,
              "edu_start_year": str(ed.start_year) if ed.start_year else None,
              "edu_end_year": str(ed.end_year) if ed.end_year else None}
    got = _fit(f, values.get(cat), "profile", f"education[{i}] ({ed.institution})")
    if got is None and cat == "edu_degree" and f.options:
        return None  # degree names differ between portals: you pick the matching option once, then it is remembered
    return got


def from_resume(f: FormField, ctx: Context) -> AnswerProposal | None:
    r = ctx.resume
    if f.category == "full_name" and r.get("name"):
        return _fit(f, " ".join(w.capitalize() if w.isupper() else w for w in str(r["name"]).split()), "resume",
                    "base_resume.name")
    if f.category in ("linkedin", "github"):
        for c in r.get("contact") or []:
            if f.category in str(c.get("url") or ""):
                return _fit(f, c["url"], "resume", "base_resume.contact")
    return None


def from_memory(f: FormField, ctx: Context, sensitive: bool) -> AnswerProposal | None:
    m = answer_memory.recall(f.label, f.category, company=ctx.company, role=ctx.title, country=ctx.country)
    if not m:
        return None
    out = _fit(f, m["answer"], "memory", f"answer memory #{m['id']} (approved {m['approved_at'][:10]})",
               review=m["sensitivity"] != "normal", sensitive=sensitive or m["sensitivity"] == "sensitive")
    if out:
        repo.bump_memory_use(m["id"])
    return out


def classify_fields(fields: list[FormField], *, budget: Budget | None = None, app_id: int | None = None) -> None:
    """Set category/sensitivity deterministically; send the leftovers to the LLM in one batch."""
    unknown = []
    for f in fields:
        if f.category is None:
            cat, sens = classify(f.label, f.name or f.automation_id, f.type)
            f.category, f.sensitivity = cat, sens
        if f.category is None and f.sensitivity == "normal" and f.type not in ("file", "password"):
            unknown.append(f)
    p = get_provider()
    if not unknown or not p.available():
        return
    cats = sorted({c for c, _, _ in CATEGORY_RULES})
    items = [{"ref": f.ref, "label": redact(f.label), "type": f.type, "options": [redact(o.label) for o in f.options][:15]}
             for f in unknown]
    try:
        out = p.structured(FieldClassificationBatch, prompts.FIELD_CLASSIFIER.replace("{categories}", ", ".join(cats)),
                           prompts.untrusted(str(items), 8000), purpose="field_classification",
                           prompt_version=prompts.FIELD_CLASSIFIER_V, budget=budget, app_id=app_id)
    except (LLMUnavailable, LLMBudgetExceeded, ValueError) as e:
        log.info("field classification skipped: %s", e)
        return
    except Exception as e:
        log.warning("field classification failed: %s", type(e).__name__)
        return
    by_ref = {f.ref: f for f in unknown}
    sens_of = {c: s for c, _, s in CATEGORY_RULES}
    for item in out.items:
        hit = by_ref.get(item.ref)
        if hit and item.category in sens_of:
            hit.category, hit.sensitivity = item.category, sens_of[item.category]  # type: ignore[assignment]


def resolve_answers(fields: list[FormField], ctx: Context, *, budget: Budget | None = None,
                    app_id: int | None = None, use_llm: bool = True) -> list[AnswerProposal]:
    use_llm = use_llm and ctx.p.allow_llm_processing
    if use_llm:
        classify_fields(fields, budget=budget, app_id=app_id)
    else:
        for f in fields:
            if f.category is None:
                f.category, f.sensitivity = classify(f.label, f.name or f.automation_id, f.type)
    sens_of = {c: s for c, _, s in CATEGORY_RULES}
    for f in fields:  # adapters may preset a category; make sure its sensitivity follows
        if f.category in sens_of and f.sensitivity == "normal":
            f.sensitivity = sens_of[f.category]  # type: ignore[assignment]
    out: list[AnswerProposal] = []
    llm_queue: list[FormField] = []
    for f in fields:
        if f.type == "file":
            out.append(AnswerProposal(ref=f.ref, label=f.label, category=f.category,
                                      status="RESOLVED" if f.category == "resume" else "SKIP", source="portal",
                                      value="(resume file)" if f.category == "resume" else None,
                                      reason=None if f.category == "resume" else "only your resume is uploaded"))
            continue
        if f.sensitivity == "credential" or f.category in ("password", "otp"):
            out.append(AnswerProposal(ref=f.ref, label=f.label, category=f.category, status="CREDENTIAL",
                                      reason="sign-in details are never filled automatically"))
            continue
        if f.sensitivity == "declaration" or f.category == "declaration":
            out.append(AnswerProposal(ref=f.ref, label=f.label, category="declaration", status="DECLARATION",
                                      reason="you confirm declarations yourself at review"))
            continue
        sensitive = f.sensitivity == "sensitive"
        key_candidates = (f.ref, normalize_question(f.label))
        explicit = next((ctx.explicit[k] for k in key_candidates if k in ctx.explicit), None)
        if explicit is not None:
            fitted = _fit(f, explicit, "user", "your answer for this application", sensitive=sensitive) \
                or (_ans(f, explicit, "user", "your answer", sensitive=sensitive) if not f.options else None)
            if fitted:
                out.append(fitted)
                continue
        got = from_sections(f, ctx) or from_profile(f, ctx) or from_resume(f, ctx) or \
            from_memory(f, ctx, sensitive)
        if got:
            out.append(got)
            continue
        if f.current_value and f.type in ("text", "email", "tel", "textarea", "url", "number"):
            out.append(_ans(f, f.current_value, "portal", "already filled by the portal (e.g. resume parser)",
                            review=True))
            continue
        if sensitive or f.category in NEVER_LLM:
            out.append(_need(f, "sensitive or changing information: you decide", sensitive=sensitive))
            continue
        llm_queue.append(f)
        out.append(_need(f, "no verified answer"))
    if llm_queue and use_llm:
        matched = _match_saved_questions(llm_queue, ctx, out, budget, app_id)
        narrative = [f for f in llm_queue if f.ref not in matched and f.category is None and f.sensitivity == "normal"
                     and f.type in {"text", "textarea"} and re.match(
                         r"^(?:summari[sz]e|describe|explain|tell us|why|what interests|how would)\b",
                         normalize_question(f.label),
                     )]
        if narrative:
            _llm_proposals(narrative, ctx, out, budget, app_id)
    return out


def _saved_yes_no(field: FormField, answer: str) -> str | None:
    positive = answer.strip().casefold() in {"yes", "true"}
    if field.type in {"text", "textarea"} and not field.options:
        return "Yes" if positive else "No"
    if field.type not in {"radio", "select", "combobox"}:
        return None
    yes = [o.label for o in field.options if o.label.strip().casefold() in {"yes", "true"}]
    no = [o.label for o in field.options if o.label.strip().casefold() in {"no", "false"}]
    if len(yes) != 1 or len(no) != 1:
        return None
    return yes[0] if positive else no[0]


def _match_saved_questions(queue: list[FormField], ctx: Context, out: list[AnswerProposal],
                           budget: Budget | None, app_id: int | None) -> set[str]:
    p = get_provider()
    if not p.available():
        return set()
    fields = {f.ref: f for f in queue if f.category is None and f.sensitivity == "normal"
              and _saved_yes_no(f, "Yes") is not None and len(f.label) <= 200 and redact(f.label) == f.label}
    if not fields:
        return set()
    saved = {m["id"]: m for m in answer_memory.paraphrase_candidates(
        company=ctx.company, role=ctx.title, country=ctx.country)}
    if not saved:
        return set()
    fields = dict(list(fields.items())[:40])
    payload = {
        "current_questions": [{"ref": ref, "question": f.label} for ref, f in fields.items()],
        "saved_questions": [{"id": mid, "question": m["question"]} for mid, m in saved.items()],
    }
    try:
        batch = p.structured(SavedQuestionBatch, prompts.SAVED_QUESTION_MATCHER,
                             prompts.untrusted(json.dumps(payload, ensure_ascii=False), 40000),
                             purpose="saved_question_match", prompt_version=prompts.SAVED_QUESTION_MATCHER_V,
                             budget=budget, app_id=app_id)
    except Exception as e:  # no verified match when the provider is unavailable or returns invalid output
        log.info("saved-question matching skipped: %s", type(e).__name__)
        return set()
    counts = Counter(match.ref for match in batch.matches)
    positions = {a.ref: i for i, a in enumerate(out)}
    matched = set()
    for match in batch.matches:
        f, m = fields.get(match.ref), saved.get(match.saved_id)
        if f is None or m is None or counts[match.ref] != 1:
            continue
        value = _saved_yes_no(f, str(m["answer"]))
        if value is None:
            continue
        out[positions[f.ref]] = _ans(f, value, "memory", f"Matched saved question: {m['question']}", review=True)
        repo.bump_memory_use(m["id"])
        matched.add(f.ref)
    return matched


def _llm_proposals(queue: list[FormField], ctx: Context, out: list[AnswerProposal], budget: Budget | None,
                   app_id: int | None) -> None:
    p = get_provider()
    if not p.available():
        return
    facts = redacted_profile_for_llm(ctx.p)
    questions = [{"ref": f.ref, "label": redact(f.label), "type": f.type, "required": f.required,
                  "options": [redact(o.label) for o in f.options][:30]} for f in queue]
    try:
        batch = p.structured(AnswerBatch, prompts.ANSWER_RESOLVER,
                             f"Verified applicant facts: {facts}\nJob: {ctx.title} at {ctx.company}\n"
                             f"Questions:\n{prompts.untrusted(str(questions), 10000)}",
                             purpose="answer_resolution", prompt_version=prompts.ANSWER_RESOLVER_V,
                             budget=budget, app_id=app_id)
    except (LLMUnavailable, LLMBudgetExceeded, ValueError) as e:
        log.info("LLM answers skipped: %s", e)
        return
    except Exception as e:
        log.warning("LLM answers failed: %s", type(e).__name__)
        return
    by_ref = {f.ref: f for f in queue}
    idx = {a.ref: i for i, a in enumerate(out)}
    for a in batch.answers:
        f = by_ref.get(a.ref)
        if not f or a.status != "RESOLVED" or not a.value or not a.evidence:
            continue
        fitted = _fit(f, a.value, "llm", a.evidence, review=True)
        if fitted and a.ref in idx:
            out[idx[a.ref]] = fitted
