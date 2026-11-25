"""OpenAI-compatible LLM client with structured (Pydantic) outputs, budgets and usage tracking.

Works with OpenAI, Azure-compatible gateways, OpenRouter, Ollama or LM Studio (set LLM_BASE_URL).
If no model is configured, `available()` is False and every caller falls back to deterministic logic.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from backend.config import get_settings
from backend.database import repositories as repo
from backend.security.secrets import llm_api_key

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(Exception):
    pass


class LLMBudgetExceeded(Exception):
    pass


@dataclass
class Budget:
    max_calls: int
    max_tokens: int
    calls: int = 0
    tokens: int = 0
    by_purpose: dict[str, int] = field(default_factory=dict)

    def check(self) -> None:
        if self.calls >= self.max_calls:
            raise LLMBudgetExceeded(f"LLM call limit reached ({self.max_calls})")
        if self.tokens >= self.max_tokens:
            raise LLMBudgetExceeded(f"LLM token limit reached ({self.max_tokens})")


class LLMProvider:
    def __init__(self) -> None:
        s = get_settings()
        self.model = s.llm_model
        self.base_url = s.llm_base_url or None
        self._client = None

    def available(self) -> bool:
        return bool(self.model) and (bool(llm_api_key()) or bool(self.base_url))

    def _get_client(self):
        if self._client is None:
            if not self.available():
                raise LLMUnavailable("No LLM configured (set LLM_MODEL and OPENAI_API_KEY or LLM_BASE_URL)")
            from openai import OpenAI

            self._client = OpenAI(api_key=llm_api_key() or "not-needed", base_url=self.base_url, timeout=60,
                                  max_retries=get_settings().max_retries)
        return self._client

    def structured(self, schema: type[T], system: str, user: str, *, purpose: str, prompt_version: str,
                   budget: Budget | None = None, app_id: int | None = None) -> T:
        """Ask for JSON matching `schema`. One repair attempt on invalid output, then raise."""
        if budget:
            budget.check()
        client = self._get_client()
        s = get_settings()
        schema_json = json.dumps(schema.model_json_schema())
        messages = [{"role": "system", "content": system + "\n\nReply with one JSON object only, matching this JSON "
                                                           "schema:\n" + schema_json},
                    {"role": "user", "content": user}]
        last_err: Exception | None = None
        for _attempt in range(2):
            ok, usage_in, usage_out = False, 0, 0
            try:
                resp = client.chat.completions.create(model=self.model, messages=messages, temperature=0,
                                                      response_format={"type": "json_object"})
                usage_in = getattr(resp.usage, "prompt_tokens", 0) or 0
                usage_out = getattr(resp.usage, "completion_tokens", 0) or 0
                text = resp.choices[0].message.content or ""
                text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
                out = schema.model_validate_json(text)
                ok = True
                return out
            except (ValidationError, ValueError) as e:
                last_err = e
                messages.append({"role": "user", "content": f"That was not valid for the schema ({str(e)[:300]}). "
                                                            "Return corrected JSON only."})
            finally:
                cost = usage_in / 1000 * s.llm_cost_per_1k_input + usage_out / 1000 * s.llm_cost_per_1k_output
                if budget:
                    budget.calls += 1
                    budget.tokens += usage_in + usage_out
                    budget.by_purpose[purpose] = budget.by_purpose.get(purpose, 0) + 1
                try:
                    repo.record_llm_usage(application_id=app_id, purpose=purpose, model=self.model,
                                          prompt_version=prompt_version, input_tokens=usage_in,
                                          output_tokens=usage_out, cost_usd=cost, ok=ok)
                except Exception:  # pragma: no cover - tracking must never break the workflow
                    log.exception("could not record LLM usage")
            if budget:
                budget.check()
        raise ValueError(f"LLM output failed validation twice: {last_err}")


_provider: LLMProvider | None = None


def get_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = LLMProvider()
    return _provider


def set_provider(p: LLMProvider | None) -> None:
    """Tests inject a fake provider here."""
    global _provider
    _provider = p
