"""Request bodies for the API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class StartRequest(BaseModel):
    job_id: str = Field(max_length=200)
    resume_choice: Literal["tailored", "original"] = "tailored"


class AnswerRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    remember: list[str] = Field(default_factory=list)
    declarations_confirmed: list[str] = Field(default_factory=list)
    verify_manual_submission: bool = False


class ResumeChoice(BaseModel):
    choice: Literal["tailored", "original"]


class ApproveRequest(BaseModel):
    snapshot_hash: str = Field(min_length=64, max_length=64)
    declarations_confirmed: list[str] = Field(default_factory=list)


class SubmitRequest(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class TailorRequest(BaseModel):
    job_id: str = Field(max_length=200)


class OutcomeRequest(BaseModel):
    outcome: Literal["APPLIED", "UNDER_REVIEW", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"] | None


class MemoryCreate(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2000)
    company: str | None = None
    reuse_allowed: bool = True


class MemoryUpdate(BaseModel):
    answer: str | None = Field(default=None, max_length=2000)
    reuse_allowed: bool | None = None
    company: str | None = None
    role: str | None = None
    country: str | None = None
