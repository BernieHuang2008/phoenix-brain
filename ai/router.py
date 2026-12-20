from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException

from ai import store
from ai.models import ModelCreate, ModelPublic, ModelUpdate

router = APIRouter(prefix="/api/settings/models")


def _not_found(exc: FileNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


@router.get("", response_model=list[ModelPublic])
def list_models() -> list[ModelPublic]:
    return store.list_models()


@router.post("", response_model=ModelPublic)
def create_model(payload: ModelCreate) -> ModelPublic:
    return store.create_model(payload)


@router.patch("/{model_id}", response_model=ModelPublic)
def update_model(model_id: str, payload: ModelUpdate) -> ModelPublic:
    try:
        return store.update_model(model_id, payload)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.delete("/{model_id}")
def delete_model(model_id: str) -> dict[str, bool]:
    try:
        store.delete_model(model_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    return {"ok": True}


@router.get("/{model_id}/balance")
async def get_model_balance(model_id: str) -> dict:
    try:
        config = store.get_model(model_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from ai.billing import detect_provider

    if detect_provider(config) != "deepseek":
        raise HTTPException(status_code=400, detail="balance endpoint is for DeepSeek models")
    base = config.api_base.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    url = f"{base}/user/balance"
    headers = {"Authorization": f"Bearer {config.api_key}"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"balance request failed: {exc}") from exc
    if response.is_error:
        raise HTTPException(status_code=502, detail=response.text[:500])
    return response.json()


@router.post("/{model_id}/default", response_model=ModelPublic)
def set_default(model_id: str) -> ModelPublic:
    try:
        return store.set_default_model(model_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
