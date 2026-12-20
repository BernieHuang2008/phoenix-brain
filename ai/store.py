from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ai.models import ModelConfig, ModelCreate, ModelPublic, ModelUpdate, to_public, utc_now
from config import credential_secret, data_dir, ensure_data_layout


def _fernet() -> Fernet | None:
    secret = credential_secret()
    if not secret:
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def _encrypt_api_key(value: str) -> str:
    if not value or value.startswith("enc:v1:"):
        return value
    fernet = _fernet()
    if fernet is None:
        return value
    token = fernet.encrypt(value.encode("utf-8")).decode("ascii")
    return f"enc:v1:{token}"


def _decrypt_api_key(value: str) -> str:
    if not value or not value.startswith("enc:v1:"):
        return value
    fernet = _fernet()
    if fernet is None:
        raise RuntimeError(
            "CREDENTIAL_SECRET is required to decrypt stored model API keys"
        )
    try:
        return fernet.decrypt(value[len("enc:v1:"):].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError(
            "failed to decrypt stored model API key (CREDENTIAL_SECRET changed?)"
        ) from exc


def _models_file() -> Path:
    ensure_data_layout()
    return data_dir() / "settings" / "models.json"


def _load() -> list[ModelConfig]:
    path = _models_file()
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    models: list[ModelConfig] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            item = dict(item)
            try:
                item["api_key"] = _decrypt_api_key(str(item.get("api_key") or ""))
            except RuntimeError:
                raise
        try:
            models.append(ModelConfig.model_validate(item))
        except ValueError:
            continue
    return models


def _save(models: list[ModelConfig]) -> None:
    path = _models_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    payload = []
    for model in models:
        data = model.model_dump()
        data["api_key"] = _encrypt_api_key(str(data.get("api_key") or ""))
        payload.append(data)
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def _normalize_defaults(models: list[ModelConfig], preferred_id: str | None = None) -> None:
    if not models:
        return
    if preferred_id:
        for model in models:
            model.is_default = model.id == preferred_id
        return
    if any(model.is_default for model in models):
        seen = False
        for model in models:
            if model.is_default:
                if seen:
                    model.is_default = False
                seen = True
        return
    enabled = next((m for m in models if m.enabled), models[0])
    enabled.is_default = True


def list_models() -> list[ModelPublic]:
    return [to_public(model) for model in _load()]


def get_model(model_id: str) -> ModelConfig:
    for model in _load():
        if model.id == model_id:
            return model
    raise FileNotFoundError(f"model not found: {model_id}")


def get_default_model() -> ModelConfig:
    models = _load()
    if not models:
        raise ValueError("no models configured; add one in Settings")
    for model in models:
        if model.is_default and model.enabled:
            return model
    for model in models:
        if model.enabled:
            return model
    raise ValueError("no enabled models configured")


def create_model(payload: ModelCreate) -> ModelPublic:
    models = _load()
    now = utc_now()
    config = ModelConfig(
        id=str(uuid.uuid4()),
        created_at=now,
        updated_at=now,
        **payload.model_dump(),
    )
    if not models:
        config.is_default = True
    models.append(config)
    _normalize_defaults(models, config.id if payload.is_default else None)
    _save(models)
    return to_public(config if config.is_default else next(m for m in models if m.id == config.id))


def update_model(model_id: str, payload: ModelUpdate) -> ModelPublic:
    models = _load()
    target = next((m for m in models if m.id == model_id), None)
    if target is None:
        raise FileNotFoundError(f"model not found: {model_id}")
    updates = payload.model_dump(exclude_unset=True)
    if "api_key" in updates and not updates["api_key"]:
        updates.pop("api_key")
    for key, value in updates.items():
        if value is not None:
            setattr(target, key, value)
    target.updated_at = utc_now()
    _normalize_defaults(models, target.id if updates.get("is_default") else None)
    _save(models)
    return to_public(next(m for m in models if m.id == model_id))


def delete_model(model_id: str) -> None:
    models = _load()
    remaining = [m for m in models if m.id != model_id]
    if len(remaining) == len(models):
        raise FileNotFoundError(f"model not found: {model_id}")
    _normalize_defaults(remaining)
    _save(remaining)


def set_default_model(model_id: str) -> ModelPublic:
    models = _load()
    target = next((m for m in models if m.id == model_id), None)
    if target is None:
        raise FileNotFoundError(f"model not found: {model_id}")
    _normalize_defaults(models, model_id)
    _save(models)
    return to_public(next(m for m in models if m.id == model_id))
