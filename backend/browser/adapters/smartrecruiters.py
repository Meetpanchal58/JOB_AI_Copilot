"""SmartRecruiters (jobs.smartrecruiters.com). "I'm interested" opens a one-page or multi-step form."""
from __future__ import annotations

from backend.browser.adapters.base import BaseATSAdapter


class SmartRecruitersAdapter(BaseATSAdapter):
    name = "smartrecruiters"
    multi_page = True
