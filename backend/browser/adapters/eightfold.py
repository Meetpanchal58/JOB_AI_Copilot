"""Eightfold (*.eightfold.ai) PCS career sites. Apply opens a form; some tenants hand off to Workday,
in which case the workflow re-detects the hiring system on the new page."""
from __future__ import annotations

from backend.browser.adapters.base import BaseATSAdapter


class EightfoldAdapter(BaseATSAdapter):
    name = "eightfold"
    multi_page = True
