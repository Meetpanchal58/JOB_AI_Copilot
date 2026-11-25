"""Application settings, read from environment variables and an optional .env file.

Every path is resolved against the repository root so the app behaves the same
whichever directory uvicorn is started from. Human approval before submission is
not a setting: it is enforced in code (see backend/browser/submission_guard.py).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), env_file_encoding="utf-8", extra="ignore")

    app_host: str = "127.0.0.1"
    app_port: int = 8000

    llm_provider: str = "openai"  # any OpenAI-compatible endpoint
    llm_model: str = ""
    llm_base_url: str = ""  # e.g. https://api.openai.com/v1, or a local Ollama/LM Studio URL
    openai_api_key: str = ""  # falls back to the OS keyring (service "meet-role-feed", user "llm")
    llm_cost_per_1k_input: float = 0.0
    llm_cost_per_1k_output: float = 0.0

    database_url: str = "sqlite:///private/applications.db"
    checkpoint_db: str = "private/checkpoints/graph.db"

    browser_headless: bool = False
    browser_profile_dir: str = "private/browser_profile"
    browser_executable: str = ""  # optional path to a Chromium binary
    browser_channel: str = ""  # optional: "chrome" or "msedge" to use an installed browser

    private_dir: str = "private"
    web_dir: str = "web"
    jobs_file: str = "web/data/jobs.json"
    ats_config: str = "collector/ats_config.json"

    max_concurrent_applications: int = 1
    enable_resume_tailoring: bool = True
    enable_ai_browser_fallback: bool = True

    max_browser_actions: int = 100
    max_llm_calls: int = 20
    max_llm_tokens: int = 60000
    max_retries: int = 3
    max_workflow_steps: int = 150
    max_workflow_seconds: int = 1800
    action_timeout_ms: int = 15000
    navigation_timeout_ms: int = 45000
    submit_confirm_seconds: int = 30

    # Test-only: lets the mock ATS portals on http://127.0.0.1 count as "official".
    # Never set this in normal use.
    allow_local_test_portals: bool = False

    log_level: str = "INFO"

    extra_allowed_hosts: list[str] = Field(default_factory=list)

    # Hosted dashboard only (backend/dashboard.py). Off by default, so the hosted page stays a read-only feed.
    hosted_tailoring: bool = False
    hosted_resume_file: str = ""  # mounted Secret Manager file holding base_resume.json
    hosted_profile_file: str = ""  # optional mounted applicant_profile.json

    @field_validator("app_host")
    @classmethod
    def _localhost_only(cls, v: str) -> str:
        if v not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("APP_HOST must be a loopback address; this app holds personal data and must not be exposed")
        return v

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    @property
    def private_path(self) -> Path:
        return self.path(self.private_dir)

    @property
    def resumes_dir(self) -> Path:
        return self.private_path / "generated_resumes"

    @property
    def screenshots_dir(self) -> Path:
        return self.private_path / "screenshots"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            rel = url[len("sqlite:///"):]
            return "sqlite:///" + str(self.path(rel))
        return url

    def ensure_dirs(self) -> None:
        for d in (self.private_path, self.resumes_dir, self.screenshots_dir, self.path(self.browser_profile_dir),
                  self.path(self.checkpoint_db).parent):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
