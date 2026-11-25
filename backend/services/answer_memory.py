"""Answers you approved once, reused only when the context matches.

- normal answers: reused for the same question (or category) when company/role/country context fits.
- volatile answers (salary, notice period, start date): expire after 30 days and are always flagged for review.
- sensitive answers (demographics, disability...): reused only if you ticked "reuse" for that answer.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from typing import Any

from backend.database import repositories as repo
from backend.security.redact import redact
from backend.services.jobs import company_key
from backend.services.normalize import CATEGORY_RULES, classify, normalize_question

VOLATILE_DAYS = 30
COMPANY_SPECIFIC = {"company_interest", "hiring_team_message", "cover_letter"}


def remember(question: str, answer: str, *, company: str | None = None, role: str | None = None,
             country: str | None = None, reuse_allowed: bool = True, category: str | None = None,
             scope_company: bool = False) -> dict[str, Any]:
    cat, sens = classify(question)
    if category and sens == "normal":
        sens = next((rule_sens for rule_cat, _, rule_sens in CATEGORY_RULES if rule_cat == category), sens)
    category = category or cat
    sensitivity = "volatile" if sens == "volatile" else "sensitive" if sens in ("sensitive",) else "normal"
    if sens in ("declaration", "credential"):
        raise ValueError("declarations and credentials are never stored in answer memory")
    company_scope = company_key(company) if company and scope_company else None
    if category in COMPANY_SPECIFIC and not company_scope:
        raise ValueError("Enter the company for this answer. Use Profile for a reusable general message.")
    expires = dt.datetime.utcnow() + dt.timedelta(days=VOLATILE_DAYS) if sensitivity == "volatile" else None
    return repo.upsert_memory(question=question, normalized=normalize_question(question), answer=answer,
                              category=category, company=company_scope,
                              role=role, country=country, sensitivity=sensitivity,
                              reuse_allowed=reuse_allowed, expires_at=expires)


def recall(question: str, category: str | None, *, company: str, role: str | None,
           country: str | None) -> dict[str, Any] | None:
    """Best matching reusable answer, or None. Expired and non-reusable answers never match."""
    norm = normalize_question(question)
    best: tuple[int, dict[str, Any]] | None = None
    candidates = repo.memory_candidates(norm, category)
    if category == "reason_for_change":
        candidates += [m for m in repo.list_memory() if m["category"] is None
                       and m["normalized_question"] != norm and classify(m["question"])[0] == category]
    for m in _reusable(candidates, company, role, country):
        if category in COMPANY_SPECIFIC and (not m["company"] or m["normalized_question"] != norm):
            continue  # use the same question for the same employer; profile defaults are separate
        score = (4 if m["normalized_question"] == norm else 0) + (2 if m["company"] else 0) + (1 if m["role"] else 0)
        if m["sensitivity"] == "sensitive" and m["normalized_question"] != norm:
            continue  # sensitive answers need the same question, not just the same category
        if best is None or score > best[0]:
            best = (score, m)
    return best[1] if best else None


def _reusable(rows: list[dict[str, Any]], company: str, role: str | None,
              country: str | None) -> Iterator[dict[str, Any]]:
    now = dt.datetime.utcnow()
    ck = company_key(company)
    for m in rows:
        if not m["reuse_allowed"]:
            continue
        if m["expires_at"] and dt.datetime.fromisoformat(m["expires_at"].rstrip("Z")) <= now:
            continue
        if m["company"] and m["company"] != ck:
            continue
        if m["role"] and m["role"].casefold() != (role or "").casefold():
            continue
        if m["country"] and m["country"].casefold() != (country or "").casefold():
            continue
        yield m


def paraphrase_candidates(*, company: str, role: str, country: str) -> list[dict[str, Any]]:
    """Only reusable, ordinary yes/no answers to previously unclassified questions."""
    return [
        m for m in _reusable(repo.list_memory(), company, role, country)
        if m["sensitivity"] == "normal" and m["category"] is None
        and classify(m["question"]) == (None, "normal")
        and m["answer"].strip().casefold() in {"yes", "no", "true", "false"}
        and len(m["question"]) <= 200 and redact(m["question"]) == m["question"]
    ][:40]
