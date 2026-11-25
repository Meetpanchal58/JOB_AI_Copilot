"""Typed workflow state. Only plain JSON-serialisable data: no browser objects (those live in BrowserManager)."""
from __future__ import annotations

from typing import Any, TypedDict


class ApplicationState(TypedDict, total=False):
    application_id: int
    job_id: str
    requisition_id: str | None
    company: str
    title: str
    apply_url: str

    ats_type: str | None
    ats_how: str | None
    browser_session_id: str | None

    resume_choice: str  # tailored | original
    resume_version_id: int | None
    resume_path: str | None
    resume_sha: str | None
    resume_uploaded_pages: list[int]
    tailoring_report: dict[str, Any] | None
    analysis: dict[str, Any] | None

    page_index: int
    page_heading: str | None
    page_url: str | None
    page_attempts: int
    fields: list[dict[str, Any]]  # current page FormField dicts
    answers: list[dict[str, Any]]  # current page AnswerProposal dicts
    all_answers: dict[str, dict[str, Any]]  # every resolved answer so far, keyed by "<page>:<ref>"
    explicit_answers: dict[str, str]  # answers you typed (keyed by field ref or normalised question)
    declarations: list[dict[str, Any]]  # {key, label, page_index, required, confirmed}
    confirmed_declarations: list[str]  # declaration keys you confirmed
    validation_errors: list[str]
    warnings: list[str]

    needs: dict[str, Any] | None  # what the current interrupt asks you for
    approval_hash: str | None
    approval_snapshot: dict[str, Any] | None
    pending_action: dict[str, Any] | None  # last resume value from you

    status: str
    submission_status: str | None
    confirmation_ref: str | None
    error: str | None

    route: str
    step_count: int
    active_seconds: float
    metrics: dict[str, Any]
