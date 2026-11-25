"""Generic company portals: inspection-driven filling with the shared answer resolver.

Unknown layouts that the generic logic can't make sense of go to the AI planner (ai_fallback.py) if
enabled, and otherwise to assisted manual mode: you act in the browser and press Continue.
"""
from __future__ import annotations

from backend.browser.adapters.base import BaseATSAdapter


class GenericAdapter(BaseATSAdapter):
    name = "generic"
    multi_page = True
