"""Answers you approved once, reused only when the context matches.

- normal answers: reused for the same question (or category) when company/role/country context fits.
- volatile answers (salary, notice period, start date): expire after 30 days and are always flagged for review.
- sensitive answers (demographics, disability...): reused only if you ticked "reuse" for that answer.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from backend.database import repositories as repo
from backend.services.jobs import company_key
from backend.services.normalize import classify, normalize_question

VOLATILE_DAYS = 30


def remember(question: str, answer: str, *, company: str | None = None, role: str | None = None,
             country: str | None = None, reuse_allowed: bool = True, category: str | None = None,
             scope_company: bool = False) -> dict[str, Any]:
    cat, sens = classify(question)
    category = category or cat
    sensitivity = "volatile" if sens == "volatile" else "sensitive" if sens in ("sensitive",) else "normal"
    if sens in ("declaration", "credential"):
        raise ValueError("declarations and credentials are never stored in answer memory")
    expires = dt.datetime.utcnow() + dt.timedelta(days=VOLATILE_DAYS) if sensitivity == "volatile" else None
    return repo.upsert_memory(question=question, normalized=normalize_question(question), answer=answer,
                              category=category, company=company_key(company) if (company and scope_company) else None,
                              role=role, country=country, sensitivity=sensitivity,
                              reuse_allowed=reuse_allowed, expires_at=expires)


def recall(question: str, category: str | None, *, company: str, role: str | None,
           country: str | None) -> dict[str, Any] | None:
    """Best matching reusable answer, or None. Expired and non-reusable answers never match."""
    norm = normalize_question(question)
    now = dt.datetime.utcnow()
    ck = company_key(company)
    best: tuple[int, dict[str, Any]] | None = None
    for m in repo.memory_candidates(norm, category):
        if not m["reuse_allowed"]:
            continue
        if m["expires_at"] and dt.datetime.fromisoformat(m["expires_at"].rstrip("Z")) < now:
            continue
        if m["company"] and m["company"] != ck:
            continue
        if m["role"] and role and m["role"].lower() != role.lower():
            continue
        if m["country"] and country and m["country"].lower() != country.lower():
            continue
        score = (4 if m["normalized_question"] == norm else 0) + (2 if m["company"] else 0) + (1 if m["role"] else 0)
        if m["sensitivity"] == "sensitive" and m["normalized_question"] != norm:
            continue  # sensitive answers need the same question, not just the same category
        if best is None or score > best[0]:
            best = (score, m)
    return best[1] if best else None
