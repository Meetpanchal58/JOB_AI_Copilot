"""A scripted stand-in for the LLM provider: returns canned structured outputs per purpose."""
from __future__ import annotations

from typing import Any

from backend.llm.provider import Budget


class FakeLLM:
    def __init__(self, outputs: dict[str, Any]):
        self.outputs, self.calls = outputs, []
        self.model = "fake"

    def available(self) -> bool:
        return True

    def structured(self, schema, system, user, *, purpose, prompt_version, budget: Budget | None = None, app_id=None):
        if budget:
            budget.check()
            budget.calls += 1
        self.calls.append({"purpose": purpose, "system": system, "user": user})
        out = self.outputs.get(purpose)
        if out is None:
            raise ValueError("no scripted output")
        return schema.model_validate(out)
