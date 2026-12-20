from __future__ import annotations

from fastapi import APIRouter, HTTPException

from skills import registry
from skills.registry import SkillDetail, SkillMeta, SkillUpdate, SkillWrite

router = APIRouter(prefix="/api/skills")


@router.get("", response_model=list[SkillMeta])
def list_skills() -> list[SkillMeta]:
    return registry.list_skills()


@router.get("/{name}", response_model=SkillDetail)
def get_skill(name: str) -> SkillDetail:
    try:
        return registry.get_skill(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("", response_model=SkillDetail)
def create_skill(payload: SkillWrite) -> SkillDetail:
    try:
        return registry.create_skill(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{name}", response_model=SkillDetail)
def update_skill(name: str, payload: SkillUpdate) -> SkillDetail:
    try:
        return registry.update_skill(name, payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{name}")
def delete_skill(name: str) -> dict[str, bool]:
    try:
        registry.delete_skill(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}
