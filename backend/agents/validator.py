"""Application-level validation and the approval snapshot.

The snapshot is what you approve. Its hash binds your approval to: application and job identity,
requisition ID, destination domain, every completed answer, the resume file hash and the required
declarations. Change any of these and the approval no longer matches.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from backend.security.url_policy import host_of


def answer_rows(state: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for key, a in sorted((state.get("all_answers") or {}).items()):
        if a.get("status") == "RESOLVED" and a.get("value") not in (None, ""):
            rows.append({"key": key, "label": a.get("label"), "value": a.get("value"), "source": a.get("source"),
                         "evidence": a.get("evidence"), "review_required": bool(a.get("review_required")),
                         "sensitive": bool(a.get("sensitive"))})
    return rows


def build_snapshot(state: Mapping[str, Any], page_url: str) -> dict[str, Any]:
    return {
        "application_id": state.get("application_id"),
        "job_id": state.get("job_id"),
        "company": state.get("company"),
        "title": state.get("title"),
        "requisition_id": state.get("requisition_id"),
        "destination_domain": host_of(page_url),
        "answers": [[r["key"], r["label"], r["value"]] for r in answer_rows(state)],
        "resume_sha256": state.get("resume_sha"),
        "declarations": sorted(d["label"] for d in (state.get("declarations") or []) if d.get("required")),
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def missing_items(state: Mapping[str, Any]) -> list[str]:
    out = []
    for key, a in (state.get("all_answers") or {}).items():
        if a.get("status") == "HUMAN_INPUT_REQUIRED":
            out.append(a.get("label") or key)
    return out


def review_warnings(state: Mapping[str, Any]) -> list[str]:
    w = list(state.get("warnings") or [])
    for r in answer_rows(state):
        if r["review_required"]:
            w.append(f"Check “{r['label']}”: {r['value']} (from {r['source']})")
    return w
