"""API keys come from the environment, else from the OS keyring. Never from source code or the database."""
from __future__ import annotations

import logging

from backend.config import get_settings

SERVICE = "meet-role-feed"
log = logging.getLogger(__name__)


def llm_api_key() -> str | None:
    key = get_settings().openai_api_key
    if key:
        return key
    try:
        import keyring

        return keyring.get_password(SERVICE, "llm") or None
    except Exception:  # keyring backend missing (headless Linux) - fine, the app runs without an LLM
        log.debug("keyring unavailable")
        return None


def store_llm_api_key(key: str) -> None:
    import keyring

    keyring.set_password(SERVICE, "llm", key)
