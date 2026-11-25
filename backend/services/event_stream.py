"""Progress events: persisted to application_events and fanned out to SSE listeners.

Events are what the backend actually did; the frontend never simulates progress.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from backend.database import repositories as repo
from backend.security.redact import redact


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[int, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def publish(self, app_id: int, kind: str, message: str, step: str | None = None, state: str = "done",
                data: dict[str, Any] | None = None) -> dict[str, Any]:
        ev = repo.add_event(app_id, kind, redact(message), step=step, state=state, data=data or {})
        for q in list(self._subs.get(app_id, ())):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:  # pragma: no cover - slow client; it will catch up from the DB
                pass
        return ev

    def subscribe(self, app_id: int) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        self._subs[app_id].add(q)
        return q

    def unsubscribe(self, app_id: int, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs[app_id].discard(q)


bus = EventBus()
