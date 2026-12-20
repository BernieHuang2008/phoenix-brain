from __future__ import annotations

from fastapi import APIRouter

from ai.prompts import list_prompts

router = APIRouter(prefix="/api")


@router.get("/prompts")
def get_prompts() -> list[dict[str, object]]:
    return list_prompts()
