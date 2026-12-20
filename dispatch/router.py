from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from dispatch.service import dispatch_message

router = APIRouter(prefix="/api")


class DispatchRequest(BaseModel):
    message: str
    model_id: str | None = None


@router.post("/dispatch")
async def dispatch(payload: DispatchRequest) -> dict[str, Any]:
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="message must not be empty")
    try:
        return await dispatch_message(payload.message.strip(), payload.model_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
