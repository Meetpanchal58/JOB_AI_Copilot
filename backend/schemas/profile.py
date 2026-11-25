"""Applicant profile: facts used to fill application forms that a resume does not hold.

Unknown values stay null. The form filler asks you for anything null instead of guessing.
"""
from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel, Field, field_validator

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class Employment(BaseModel):
    employer: str
    title: str
    city: str | None = None
    start: str = Field(description="YYYY-MM")
    end: str | None = Field(default=None, description="YYYY-MM, or null if current")
    current: bool = False

    @field_validator("start", "end")
    @classmethod
    def _ym(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not re.fullmatch(r"\d{4}-\d{2}", v):
            raise ValueError("use YYYY-MM")
        return v


class Education(BaseModel):
    degree: str
    institution: str
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    in_progress: bool = False
    grade: str | None = None


class Compensation(BaseModel):
    currency: str = "INR"
    current_ctc_annual: float | None = None
    expected_ctc_annual: float | None = None
    expected_ctc_note: str | None = None
    last_confirmed: str | None = Field(default=None, description="YYYY-MM-DD when you last confirmed these numbers")


class WorkAuthorization(BaseModel):
    country: str = "India"
    authorized: bool | None = None
    requires_sponsorship: bool | None = None
    other_countries: dict[str, bool] = Field(default_factory=dict)


class Preferences(BaseModel):
    preferred_locations: list[str] = Field(default_factory=list)
    open_to_relocation: bool | None = None
    work_mode: str | None = None  # hybrid | onsite | remote
    notice_period_days: int | None = None
    notice_last_confirmed: str | None = None
    earliest_start_date: str | None = None
    how_did_you_hear: str | None = None
    reason_for_change: str | None = Field(default=None, max_length=2000)
    hiring_team_message: str | None = Field(default=None, max_length=2000)


class ApplicantProfile(BaseModel):
    first_name: str | None = None
    middle_name: str | None = None
    last_name: str | None = None
    preferred_name: str | None = None
    email: str | None = None
    phone_country_code: str | None = None
    phone: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    linkedin: str | None = None
    github: str | None = None
    portfolio: str | None = None
    current_employer: str | None = None
    current_title: str | None = None
    employment: list[Employment] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    compensation: Compensation = Field(default_factory=Compensation)
    work_authorization: WorkAuthorization = Field(default_factory=WorkAuthorization)
    preferences: Preferences = Field(default_factory=Preferences)
    # Skills you have explicitly approved for resume tailoring even though the resume text does not show them.
    approved_extra_skills: list[str] = Field(default_factory=list)
    # Sensitive / EEO answers you chose to give. Empty means "ask me each time".
    sensitive_answers: dict[str, str] = Field(default_factory=dict)
    # Allow these facts to be sent to the external LLM provider (names, contact details are never sent).
    allow_llm_processing: bool = True

    def full_name(self) -> str | None:
        parts = [p for p in (self.first_name, self.middle_name, self.last_name) if p]
        return " ".join(parts) or None

    def total_experience_months(self, today: dt.date | None = None) -> int | None:
        """Months of verified employment. Overlapping jobs are not double counted."""
        if not self.employment:
            return None
        today = today or dt.date.today()
        months: set[tuple[int, int]] = set()
        for e in self.employment:
            y, m = map(int, e.start.split("-"))
            start = y * 12 + m - 1
            if e.end:  # an end month counts as worked
                ey, em = map(int, e.end.split("-"))
                stop = ey * 12 + em
            else:  # current job: completed months only
                stop = today.year * 12 + today.month - 1
            months.update((i // 12, i % 12 + 1) for i in range(start, max(start, stop)))
        return len(months)

    def total_experience_years(self, today: dt.date | None = None) -> float | None:
        m = self.total_experience_months(today)
        return None if m is None else round(m / 12, 1)


def parse_month(text: str) -> str | None:
    """'May 2024' -> '2024-05'."""
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", text or "")
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}"
