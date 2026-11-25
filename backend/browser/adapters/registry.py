"""Adapter lookup by hiring-system name."""
from __future__ import annotations

from backend.browser.adapters.ashby import AshbyAdapter
from backend.browser.adapters.base import BaseATSAdapter
from backend.browser.adapters.eightfold import EightfoldAdapter
from backend.browser.adapters.generic import GenericAdapter
from backend.browser.adapters.greenhouse import GreenhouseAdapter
from backend.browser.adapters.icims import ICIMSAdapter
from backend.browser.adapters.lever import LeverAdapter
from backend.browser.adapters.oracle_hcm import OracleHCMAdapter
from backend.browser.adapters.smartrecruiters import SmartRecruitersAdapter
from backend.browser.adapters.successfactors import SuccessFactorsAdapter
from backend.browser.adapters.workday import WorkdayAdapter

ADAPTERS: dict[str, type[BaseATSAdapter]] = {
    "workday": WorkdayAdapter, "greenhouse": GreenhouseAdapter, "lever": LeverAdapter, "ashby": AshbyAdapter,
    "smartrecruiters": SmartRecruitersAdapter, "oracle_hcm": OracleHCMAdapter,
    "successfactors": SuccessFactorsAdapter, "icims": ICIMSAdapter, "eightfold": EightfoldAdapter,
    "generic": GenericAdapter,
}


def get_adapter(name: str | None) -> BaseATSAdapter:
    return ADAPTERS.get(name or "generic", GenericAdapter)()
