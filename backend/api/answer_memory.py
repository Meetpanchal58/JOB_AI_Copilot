from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.database import repositories as repo
from backend.schemas.api import MemoryCreate, MemoryUpdate
from backend.services import answer_memory
from backend.services.jobs import company_key

router = APIRouter(prefix="/api/answer-memory", tags=["answer-memory"])


@router.get("")
def list_memory() -> list[dict[str, Any]]:
    return repo.list_memory()


@router.post("")
def add_memory(body: MemoryCreate) -> dict[str, Any]:
    try:
        return answer_memory.remember(body.question, body.answer, company=body.company,
                                      reuse_allowed=body.reuse_allowed, scope_company=bool(body.company))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.put("/{mid}")
def update_memory(mid: int, body: MemoryUpdate) -> dict[str, Any]:
    fields = body.model_dump(exclude_none=True)
    if "company" in fields:
        fields["company"] = company_key(fields["company"]) or None
    m = repo.update_memory(mid, **fields)
    if not m:
        raise HTTPException(404, "Not found")
    return m


@router.delete("/{mid}")
def delete_memory(mid: int) -> dict[str, bool]:
    if not repo.delete_memory(mid):
        raise HTTPException(404, "Not found")
    return {"deleted": True}
