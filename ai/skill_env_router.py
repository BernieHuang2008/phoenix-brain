from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ai import skill_env

router = APIRouter(prefix="/api/settings/skill-env")


class SkillEnvUpdate(BaseModel):
    values: dict[str, str]


@router.get("")
def get_skill_env() -> dict[str, Any]:
    return skill_env.public_skill_env()


@router.put("")
def put_skill_env(payload: SkillEnvUpdate) -> dict[str, Any]:
    try:
        return skill_env.update_skill_env(payload.values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
