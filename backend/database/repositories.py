"""Small data-access helpers. Each function opens its own short transaction."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.database.connection import session_scope
from backend.database.models import (
    BLOCKING,
    AnswerMemory,
    Application,
    ApplicationAnswer,
    ApplicationEvent,
    ApprovalRecord,
    LLMUsage,
    ResumeVersion,
    WorkflowStatus,
    utcnow,
)


class DuplicateApplication(Exception):
    def __init__(self, existing_id: int, status: str):
        super().__init__(f"An application for this job already exists (#{existing_id}, {status})")
        self.existing_id, self.status = existing_id, status


def app_to_dict(a: Application) -> dict[str, Any]:
    return {
        "id": a.id, "job_id": a.job_id, "company": a.company, "title": a.title, "requisition_id": a.requisition_id,
        "ats_type": a.ats_type, "apply_url": a.apply_url, "status": a.status.value,
        "outcome": a.outcome.value if a.outcome else None, "status_detail": a.status_detail,
        "resume_choice": a.resume_choice, "resume_version_id": a.resume_version_id,
        "confirmation_ref": a.confirmation_ref,
        "submitted_at": a.submitted_at.isoformat() + "Z" if a.submitted_at else None,
        "created_at": a.created_at.isoformat() + "Z", "updated_at": a.updated_at.isoformat() + "Z",
        "metrics": a.metrics or {},
    }


def find_blocking(dedupe_key: str, canonical_url: str) -> Application | None:
    with session_scope() as s:
        q = select(Application).where((Application.dedupe_key == dedupe_key) | (Application.canonical_url == canonical_url))
        for a in s.scalars(q):
            if a.status in BLOCKING:
                return a
    return None


def create_application(**fields: Any) -> dict[str, Any]:
    existing = find_blocking(fields["dedupe_key"], fields["canonical_url"])
    if existing:
        raise DuplicateApplication(existing.id, existing.status.value)
    try:
        with session_scope() as s:
            a = Application(**fields)
            s.add(a)
            s.flush()
            return app_to_dict(a)
    except IntegrityError as e:  # race: the unique index is the final word
        existing = find_blocking(fields["dedupe_key"], fields["canonical_url"])
        raise DuplicateApplication(existing.id if existing else -1, existing.status.value if existing else "?") from e


def get_application(app_id: int) -> dict[str, Any] | None:
    with session_scope() as s:
        a = s.get(Application, app_id)
        return app_to_dict(a) if a else None


def get_thread_id(app_id: int) -> str | None:
    with session_scope() as s:
        a = s.get(Application, app_id)
        return a.thread_id if a else None


def list_applications() -> list[dict[str, Any]]:
    with session_scope() as s:
        return [app_to_dict(a) for a in s.scalars(select(Application).order_by(Application.id.desc()))]


def set_status(app_id: int, status: WorkflowStatus, detail: str | None = None, **extra: Any) -> None:
    with session_scope() as s:
        a = s.get(Application, app_id)
        if a is None:
            return
        a.status = status
        a.status_detail = detail
        if status in (WorkflowStatus.CANCELLED, WorkflowStatus.FAILED, WorkflowStatus.JOB_CLOSED):
            a.dedupe_key = None  # release the slot so the job can be tried again later
        for k, v in extra.items():
            setattr(a, k, v)


def update_application(app_id: int, **fields: Any) -> None:
    with session_scope() as s:
        a = s.get(Application, app_id)
        if a is not None:
            for k, v in fields.items():
                setattr(a, k, v)


def mark_submit_attempt(app_id: int) -> bool:
    """Record a submission attempt exactly once. Returns False if one was already recorded."""
    with session_scope() as s:
        a = s.get(Application, app_id, with_for_update=True)
        if a is None or a.submit_attempted_at is not None:
            return False
        a.submit_attempted_at = utcnow()
        return True


def add_event(app_id: int, kind: str, message: str, step: str | None = None, state: str = "done",
              data: dict | None = None) -> dict[str, Any]:
    with session_scope() as s:
        e = ApplicationEvent(application_id=app_id, kind=kind, step=step, state=state, message=message, data=data or {})
        s.add(e)
        s.flush()
        return event_to_dict(e)


def event_to_dict(e: ApplicationEvent) -> dict[str, Any]:
    return {"id": e.id, "kind": e.kind, "step": e.step, "state": e.state, "message": e.message, "data": e.data,
            "at": e.created_at.isoformat() + "Z"}


def list_events(app_id: int, after_id: int = 0) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(ApplicationEvent).where(ApplicationEvent.application_id == app_id, ApplicationEvent.id > after_id) \
            .order_by(ApplicationEvent.id)
        return [event_to_dict(e) for e in s.scalars(q)]


def replace_answers(app_id: int, answers: list[dict[str, Any]]) -> None:
    with session_scope() as s:
        for old in s.scalars(select(ApplicationAnswer).where(ApplicationAnswer.application_id == app_id)):
            s.delete(old)
        for a in answers:
            s.add(ApplicationAnswer(application_id=app_id, **a))


def list_answers(app_id: int) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(ApplicationAnswer).where(ApplicationAnswer.application_id == app_id).order_by(ApplicationAnswer.id)
        return [{"field_ref": a.field_ref, "label": a.label, "category": a.category, "value": a.value,
                 "source": a.source, "evidence": a.evidence, "sensitive": a.sensitive,
                 "review_required": a.review_required, "filled": a.filled, "page_index": a.page_index}
                for a in s.scalars(q)]


# ---------------------------------------------------------------- approvals
def create_approval(app_id: int, token: str, snapshot_hash: str, snapshot: dict, declarations: list[str]) -> int:
    with session_scope() as s:
        for old in s.scalars(select(ApprovalRecord).where(ApprovalRecord.application_id == app_id,
                                                          ApprovalRecord.used_at.is_(None),
                                                          ApprovalRecord.invalidated_at.is_(None))):
            old.invalidated_at, old.invalid_reason = utcnow(), "superseded by a newer approval"
        r = ApprovalRecord(application_id=app_id, token=token, snapshot_hash=snapshot_hash, snapshot=snapshot,
                           declarations_confirmed=declarations)
        s.add(r)
        s.flush()
        return r.id


def get_approval(token: str) -> dict[str, Any] | None:
    with session_scope() as s:
        r = s.scalars(select(ApprovalRecord).where(ApprovalRecord.token == token)).first()
        if not r:
            return None
        return {"id": r.id, "application_id": r.application_id, "token": r.token, "snapshot_hash": r.snapshot_hash,
                "snapshot": r.snapshot, "declarations_confirmed": r.declarations_confirmed,
                "used_at": r.used_at, "invalidated_at": r.invalidated_at}


def consume_approval(token: str) -> bool:
    """Mark an approval used. Single use: returns False if it was already used or invalidated."""
    with session_scope() as s:
        r = s.scalars(select(ApprovalRecord).where(ApprovalRecord.token == token)).first()
        if r is None or r.used_at is not None or r.invalidated_at is not None:
            return False
        r.used_at = utcnow()
        return True


def invalidate_approvals(app_id: int, reason: str) -> int:
    n = 0
    with session_scope() as s:
        for r in s.scalars(select(ApprovalRecord).where(ApprovalRecord.application_id == app_id,
                                                        ApprovalRecord.used_at.is_(None),
                                                        ApprovalRecord.invalidated_at.is_(None))):
            r.invalidated_at, r.invalid_reason = utcnow(), reason
            n += 1
    return n


# ---------------------------------------------------------------- resumes
def add_resume_version(**fields: Any) -> dict[str, Any]:
    with session_scope() as s:
        r = ResumeVersion(**fields)
        s.add(r)
        s.flush()
        return resume_to_dict(r)


def resume_to_dict(r: ResumeVersion) -> dict[str, Any]:
    return {"id": r.id, "job_id": r.job_id, "kind": r.kind, "file_name": r.file_name, "sha256": r.sha256,
            "base_sha256": r.base_sha256, "skills": r.skills, "report": r.report,
            "created_at": r.created_at.isoformat() + "Z", "file_path": r.file_path}


def get_resume_version(rid: int) -> dict[str, Any] | None:
    with session_scope() as s:
        r = s.get(ResumeVersion, rid)
        return resume_to_dict(r) if r else None


# ---------------------------------------------------------------- answer memory
def memory_to_dict(m: AnswerMemory) -> dict[str, Any]:
    return {"id": m.id, "question": m.question, "normalized_question": m.normalized_question, "category": m.category,
            "answer": m.answer, "company": m.company, "role": m.role, "country": m.country,
            "sensitivity": m.sensitivity, "reuse_allowed": m.reuse_allowed,
            "approved_at": m.approved_at.isoformat() + "Z",
            "expires_at": m.expires_at.isoformat() + "Z" if m.expires_at else None, "times_used": m.times_used}


def list_memory() -> list[dict[str, Any]]:
    with session_scope() as s:
        return [memory_to_dict(m) for m in s.scalars(select(AnswerMemory).order_by(AnswerMemory.id.desc()))]


def memory_candidates(normalized: str, category: str | None) -> list[dict[str, Any]]:
    with session_scope() as s:
        q = select(AnswerMemory).where(AnswerMemory.normalized_question == normalized)
        rows = list(s.scalars(q))
        if category:
            rows += list(s.scalars(select(AnswerMemory).where(AnswerMemory.category == category,
                                                              AnswerMemory.normalized_question != normalized)))
        return [memory_to_dict(m) for m in rows]


def upsert_memory(question: str, normalized: str, answer: str, category: str | None, company: str | None,
                  role: str | None, country: str | None, sensitivity: str, reuse_allowed: bool,
                  expires_at: dt.datetime | None) -> dict[str, Any]:
    with session_scope() as s:
        m = s.scalars(select(AnswerMemory).where(AnswerMemory.normalized_question == normalized,
                                                 AnswerMemory.company.is_(company) if company is None
                                                 else AnswerMemory.company == company)).first()
        if m is None:
            m = AnswerMemory(question=question, normalized_question=normalized)
            s.add(m)
        m.answer, m.category, m.role, m.country = answer, category, role, country
        m.company, m.sensitivity, m.reuse_allowed, m.expires_at = company, sensitivity, reuse_allowed, expires_at
        m.approved_at = utcnow()
        s.flush()
        return memory_to_dict(m)


def update_memory(mid: int, **fields: Any) -> dict[str, Any] | None:
    with session_scope() as s:
        m = s.get(AnswerMemory, mid)
        if m is None:
            return None
        for k, v in fields.items():
            setattr(m, k, v)
        m.approved_at = utcnow()
        return memory_to_dict(m)


def delete_memory(mid: int) -> bool:
    with session_scope() as s:
        m = s.get(AnswerMemory, mid)
        if m is None:
            return False
        s.delete(m)
        return True


def bump_memory_use(mid: int) -> None:
    with session_scope() as s:
        m = s.get(AnswerMemory, mid)
        if m:
            m.times_used += 1


def record_llm_usage(**fields: Any) -> None:
    with session_scope() as s:
        s.add(LLMUsage(**fields))


def llm_totals(app_id: int | None = None) -> dict[str, Any]:
    with session_scope() as s:
        q = select(LLMUsage)
        if app_id is not None:
            q = q.where(LLMUsage.application_id == app_id)
        rows = list(s.scalars(q))
        return {"calls": len(rows), "input_tokens": sum(r.input_tokens for r in rows),
                "output_tokens": sum(r.output_tokens for r in rows),
                "cost_usd": round(sum(r.cost_usd for r in rows), 4)}
