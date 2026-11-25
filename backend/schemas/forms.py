"""Structured form metadata and answer proposals shared by the browser layer and the agents."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FieldType = Literal["text", "email", "tel", "number", "textarea", "date", "radio", "checkbox", "select",
                    "combobox", "multiselect", "file", "url", "password", "unknown"]
Source = Literal["user", "profile", "resume", "memory", "transform", "llm", "default", "portal"]
Sensitivity = Literal["normal", "volatile", "sensitive", "declaration", "credential"]


class FieldOption(BaseModel):
    label: str
    value: str | None = None


class FormField(BaseModel):
    ref: str = Field(description="Locator reference assigned by the inspector (data-mrf-ref), never by an LLM")
    label: str
    type: FieldType
    required: bool = False
    options: list[FieldOption] = Field(default_factory=list)
    current_value: str | None = None
    name: str | None = None
    placeholder: str | None = None
    automation_id: str | None = None
    section: str | None = None
    page_index: int = 0
    category: str | None = None
    sensitivity: Sensitivity = "normal"
    group_refs: list[str] = Field(default_factory=list, description="radio/checkbox members sharing one question")
    accept: str | None = None
    container: str | None = None


class AnswerProposal(BaseModel):
    ref: str
    label: str
    category: str | None = None
    value: str | None = None
    status: Literal["RESOLVED", "HUMAN_INPUT_REQUIRED", "SKIP", "DECLARATION", "CREDENTIAL"] = "RESOLVED"
    source: Source | None = None
    evidence: str | None = None
    review_required: bool = False
    sensitive: bool = False
    reason: str | None = None


class PageReport(BaseModel):
    page_index: int
    url: str
    title: str | None = None
    fields: list[FormField] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    is_review_page: bool = False
    has_next: bool = False
    needs_login: bool = False
    captcha: bool = False
    submit_label: str | None = None
