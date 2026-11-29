"""Read-only access to the feed (web/data/jobs.json) and the company config (collector/ats_config.json).

The API only ever accepts job IDs from this feed, so the browser can never be pointed at a URL the
client made up.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from collector.locations import location_ok

from backend.config import get_settings
from backend.security.url_policy import host_of


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


@lru_cache(maxsize=4)
def _load_jobs(path: str, _mtime_key: float) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return [
        {**job, "city": "Mumbai"} for job in data
        if isinstance(job, dict) and job.get("id") and location_ok(job.get("location"))
    ] if isinstance(data, list) else []


def all_jobs() -> list[dict[str, Any]]:
    p = get_settings().path(get_settings().jobs_file)
    return _load_jobs(str(p), _mtime(p))


def feed_metadata() -> dict[str, Any]:
    path = get_settings().path(get_settings().jobs_file).with_name("meta.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get_job(job_id: str) -> dict[str, Any] | None:
    return next((j for j in all_jobs() if j.get("id") == job_id), None)


@lru_cache(maxsize=2)
def _load_config(path: str, _m: float) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("companies", [])


def company_config(company: str) -> dict[str, Any] | None:
    p = get_settings().path(get_settings().ats_config)
    key = company_key(company)
    return next((c for c in _load_config(str(p), _mtime(p)) if company_key(c.get("name", "")) == key), None)


def all_company_configs() -> list[dict[str, Any]]:
    p = get_settings().path(get_settings().ats_config)
    return _load_config(str(p), _mtime(p))


def company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def company_hosts(company: str) -> list[str]:
    c = company_config(company) or {}
    hosts = [c.get("host", "")]
    return [h.lower() for h in hosts if h]


# collector "type" -> adapter name used by the browser layer
COLLECTOR_TO_ADAPTER = {"workday": "workday", "oracle": "oracle_hcm", "eightfold": "eightfold",
                        "smartrecruiters": "smartrecruiters", "lever": "lever", "greenhouse": "greenhouse",
                        "sf_rss": "successfactors", "icims": "icims", "amazon": "generic", "radancy": "generic",
                        "paradox": "generic", "bofa": "generic", "none": "generic"}


def ats_hint(job: dict[str, Any]) -> str | None:
    src = job.get("source") or (company_config(job.get("company", "")) or {}).get("type")
    return COLLECTOR_TO_ADAPTER.get(src or "") if src else None


def ats_distribution() -> dict[str, int]:
    out: dict[str, int] = {}
    for c in all_company_configs():
        a = COLLECTOR_TO_ADAPTER.get(c.get("type", "none"), "generic")
        out[a] = out.get(a, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def apply_host(job: dict[str, Any]) -> str:
    return host_of(str(job.get("applyLink") or ""))
