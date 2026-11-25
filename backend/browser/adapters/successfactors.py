"""SAP SuccessFactors career sites. Applying needs a candidate account: the workflow pauses for sign-in."""
from __future__ import annotations

from backend.browser.adapters.base import BaseATSAdapter


class SuccessFactorsAdapter(BaseATSAdapter):
    name = "successfactors"
    multi_page = True
