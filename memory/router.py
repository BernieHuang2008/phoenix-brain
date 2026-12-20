from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from memory import expertise, index, reflection
from memory.expertise import ExpertiseCreate, ExpertiseDetail, ExpertiseMeta, ExpertiseUpdate

router = APIRouter(prefix="/api")


@router.get("/expertise", response_model=list[ExpertiseMeta])
def list_expertise(
    q: str | None = None, project: str | None = None
) -> list[ExpertiseMeta]:
    if q and q.strip():
        return index.search_expertise(q, project=project)
    return expertise.list_expertise(project=project)


@router.get("/expertise/{expertise_id}", response_model=ExpertiseDetail)
def get_expertise(expertise_id: str) -> ExpertiseDetail:
    try:
        return expertise.get_expertise(expertise_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/expertise", response_model=ExpertiseDetail)
def create_expertise(payload: ExpertiseCreate) -> ExpertiseDetail:
    try:
        return expertise.create_expertise(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/expertise/{expertise_id}", response_model=ExpertiseDetail)
def update_expertise(expertise_id: str, payload: ExpertiseUpdate) -> ExpertiseDetail:
    try:
        return expertise.update_expertise(expertise_id, payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/expertise/{expertise_id}")
def delete_expertise(expertise_id: str) -> dict[str, bool]:
    try:
        expertise.delete_expertise(expertise_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


class ReflectRequest(BaseModel):
    model_id: str | None = None


@router.post("/sessions/{session_id}/reflect")
async def reflect_session(
    session_id: str, payload: ReflectRequest | None = None
) -> dict:
    try:
        return await reflection.run_reflection(
            session_id, payload.model_id if payload else None
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/reflection")
def get_reflection(session_id: str) -> dict | None:
    try:
        return reflection.get_reflection(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
