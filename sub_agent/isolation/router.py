from __future__ import annotations

from fastapi import APIRouter, HTTPException

from sub_agent.isolation import docker as docker_ops
from sub_agent.isolation import service

router = APIRouter(prefix="/api/agents/{session_id}/{agent_id}/container")


def _not_found(exc: FileNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


@router.get("", response_model=docker_ops.ContainerInfo | None)
def get_container(session_id: str, agent_id: str) -> docker_ops.ContainerInfo | None:
    try:
        return service.get_agent_container_info(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("", response_model=docker_ops.ContainerInfo)
def ensure_container(session_id: str, agent_id: str) -> docker_ops.ContainerInfo:
    try:
        return service.ensure_agent_container(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.delete("")
def delete_container(session_id: str, agent_id: str) -> dict[str, bool]:
    try:
        removed = service.remove_agent_container(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"removed": removed}
