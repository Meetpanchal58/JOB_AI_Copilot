"""Pydantic output schemas for every LLM call. Outputs that fail validation are discarded."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JDSkill(BaseModel):
    keyword: str
    mandatory: bool
    quote: str = Field(description="Short exact quote from the job description that mentions it")


class JobAnalysis(BaseModel):
    title: str | None = None
    skills: list[JDSkill] = Field(default_factory=list)
    min_years: float | None = None
    max_years: float | None = None
    responsibilities: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    location: str | None = None
    work_mode: Literal["hybrid", "onsite", "remote", "unknown"] = "unknown"
    role_family: Literal["data_analyst", "business_analyst", "data_scientist", "ml_engineer", "genai", "other"] = "other"


class FieldClassification(BaseModel):
    ref: str
    category: str | None = Field(description="One of the known categories, or null if none fits")


class FieldClassificationBatch(BaseModel):
    items: list[FieldClassification]


class SavedQuestionMatch(BaseModel):
    ref: str
    saved_id: int


class SavedQuestionBatch(BaseModel):
    matches: list[SavedQuestionMatch] = Field(default_factory=list, max_length=40)


class ProposedAnswer(BaseModel):
    ref: str
    status: Literal["RESOLVED", "HUMAN_INPUT_REQUIRED"]
    value: str | None = None
    evidence: str | None = Field(default=None, description="The verified fact this answer comes from, quoted")
    reason: str | None = None


class AnswerBatch(BaseModel):
    answers: list[ProposedAnswer]


class SkillChange(BaseModel):
    keyword: str
    category: str | None = None
    evidence: str | None = Field(default=None, description="Exact quote from the resume, or 'approved'")
    reason: str | None = None


class TailorProposal(BaseModel):
    add: list[SkillChange] = Field(default_factory=list)
    remove: list[SkillChange] = Field(default_factory=list)
    order: list[str] = Field(default_factory=list, description="Final skill items, most relevant first")


class BrowserAction(BaseModel):
    action: Literal["fill", "select", "check", "uncheck", "click_navigation", "scroll", "wait", "stop"]
    ref: str | None = None
    value: str | None = None
    reason: str


class BrowserPlan(BaseModel):
    actions: list[BrowserAction] = Field(default_factory=list, max_length=25)
    page_kind: Literal["form", "login", "review", "confirmation", "job_description", "error", "unknown"] = "unknown"
    notes: str | None = None
