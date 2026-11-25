"""SQLAlchemy models for application tracking. Schema changes go through Alembic (migrations/)."""
from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class WorkflowStatus(str, enum.Enum):
    NOT_STARTED = "NOT_STARTED"
    PREPARING = "PREPARING"
    OPENING_BROWSER = "OPENING_BROWSER"
    WAITING_FOR_LOGIN = "WAITING_FOR_LOGIN"
    FILLING_FORM = "FILLING_FORM"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    VALIDATING = "VALIDATING"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    APPROVED = "APPROVED"
    SUBMITTING = "SUBMITTING"
    SUBMITTED = "SUBMITTED"
    SUBMISSION_UNVERIFIED = "SUBMISSION_UNVERIFIED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    ALREADY_APPLIED = "ALREADY_APPLIED"
    JOB_CLOSED = "JOB_CLOSED"


TERMINAL = {WorkflowStatus.SUBMITTED, WorkflowStatus.SUBMISSION_UNVERIFIED, WorkflowStatus.FAILED,
            WorkflowStatus.CANCELLED, WorkflowStatus.ALREADY_APPLIED, WorkflowStatus.JOB_CLOSED}
# A workflow in one of these states still holds the job; a new attempt is a duplicate.
BLOCKING = {s for s in WorkflowStatus if s not in {WorkflowStatus.FAILED, WorkflowStatus.CANCELLED,
                                                   WorkflowStatus.JOB_CLOSED, WorkflowStatus.NOT_STARTED}}


class Outcome(str, enum.Enum):
    APPLIED = "APPLIED"
    UNDER_REVIEW = "UNDER_REVIEW"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        # One live application per company + ATS + requisition. Cancelled/failed attempts release the slot by
        # setting dedupe_key to NULL (SQLite allows many NULLs in a unique index).
        UniqueConstraint("dedupe_key", name="uq_applications_dedupe_key"),
        Index("ix_applications_canonical_url", "canonical_url"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(160), index=True)
    company: Mapped[str] = mapped_column(String(160))
    company_key: Mapped[str] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(300))
    requisition_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ats_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    apply_url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(String(400), nullable=True)
    thread_id: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[WorkflowStatus] = mapped_column(Enum(WorkflowStatus, native_enum=False, length=32),
                                                   default=WorkflowStatus.NOT_STARTED)
    outcome: Mapped[Outcome | None] = mapped_column(Enum(Outcome, native_enum=False, length=32), nullable=True)
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    resume_choice: Mapped[str] = mapped_column(String(20), default="tailored")  # tailored | original
    resume_version_id: Mapped[int | None] = mapped_column(ForeignKey("resume_versions.id"), nullable=True)
    confirmation_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    submit_attempted_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    answers: Mapped[list[ApplicationAnswer]] = relationship(back_populates="application", cascade="all, delete-orphan")
    events: Mapped[list[ApplicationEvent]] = relationship(back_populates="application", cascade="all, delete-orphan",
                                                          order_by="ApplicationEvent.id")


class ApplicationAnswer(Base):
    __tablename__ = "application_answers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    field_ref: Mapped[str] = mapped_column(String(120))
    page_index: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(40))  # user | profile | resume | memory | transform | llm | default
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    review_required: Mapped[bool] = mapped_column(Boolean, default=False)
    filled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped[Application] = relationship(back_populates="answers")


class AnswerMemory(Base):
    __tablename__ = "answer_memory"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    normalized_question: Mapped[str] = mapped_column(String(400), index=True)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    answer: Mapped[str] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(String(160), nullable=True)  # None = any company
    role: Mapped[str | None] = mapped_column(String(160), nullable=True)  # None = any role
    country: Mapped[str | None] = mapped_column(String(60), nullable=True)
    sensitivity: Mapped[str] = mapped_column(String(20), default="normal")  # normal | volatile | sensitive
    reuse_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    approved_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    times_used: Mapped[int] = mapped_column(Integer, default=0)


class ApplicationEvent(Base):
    __tablename__ = "application_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))  # step | status | warning | error | interrupt | action | metric
    step: Mapped[str | None] = mapped_column(String(60), nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="done")  # running | done | waiting | failed | skipped
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped[Application] = relationship(back_populates="events")


class ApprovalRecord(Base):
    __tablename__ = "approval_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(80), unique=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON)
    declarations_confirmed: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    used_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    invalidated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    invalid_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ResumeVersion(Base):
    __tablename__ = "resume_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # tailored | original
    file_name: Mapped[str] = mapped_column(String(200))
    file_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    base_sha256: Mapped[str] = mapped_column(String(64))
    skills: Mapped[list] = mapped_column(JSON, default=list)
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class LLMUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(40))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class JobAnalysisCache(Base):
    __tablename__ = "job_analysis_cache"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    jd_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prompt_version: Mapped[str] = mapped_column(String(40))
    analysis: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
