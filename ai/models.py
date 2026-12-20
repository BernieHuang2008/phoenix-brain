from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ThinkingEffort = Literal["off", "low", "medium", "high"]
Provider = Literal["auto", "deepseek", "openai"]


def _validate_max_tokens(value: int) -> int:
    if value == -1 or value >= 1:
        return value
    raise ValueError("max_tokens must be -1 (unlimited) or >= 1")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ModelConfig(BaseModel):
    id: str
    name: str
    api_base: str
    model: str
    api_key: str = ""
    provider: Provider = "auto"
    thinking_effort: ThinkingEffort = "medium"
    max_tokens: int = 4096
    temperature: float | None = Field(default=0.7, ge=0, le=2)
    enabled: bool = True
    is_default: bool = False
    created_at: str
    updated_at: str

    @field_validator("max_tokens")
    @classmethod
    def _check_max_tokens(cls, value: int) -> int:
        return _validate_max_tokens(value)


class ModelPublic(BaseModel):
    id: str
    name: str
    api_base: str
    model: str
    provider: Provider
    thinking_effort: ThinkingEffort
    max_tokens: int
    temperature: float | None
    enabled: bool
    is_default: bool
    api_key_set: bool
    api_key_hint: str
    created_at: str
    updated_at: str


def to_public(config: ModelConfig) -> ModelPublic:
    key = config.api_key.strip()
    return ModelPublic(
        id=config.id,
        name=config.name,
        api_base=config.api_base,
        model=config.model,
        provider=config.provider,
        thinking_effort=config.thinking_effort,
        max_tokens=config.max_tokens,
        temperature=config.temperature,
        enabled=config.enabled,
        is_default=config.is_default,
        api_key_set=bool(key),
        api_key_hint=f"...{key[-4:]}" if key else "",
        created_at=config.created_at,
        updated_at=config.updated_at,
    )


class ModelCreate(BaseModel):
    name: str
    api_base: str
    model: str
    api_key: str = ""
    provider: Provider = "auto"
    thinking_effort: ThinkingEffort = "medium"
    max_tokens: int = 4096
    temperature: float | None = Field(default=0.7, ge=0, le=2)
    enabled: bool = True
    is_default: bool = False

    @field_validator("max_tokens")
    @classmethod
    def _check_max_tokens(cls, value: int) -> int:
        return _validate_max_tokens(value)

    @field_validator("name", "model")
    @classmethod
    def _required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("api_base")
    @classmethod
    def _valid_base(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError("api_base must start with http:// or https://")
        return value


class ModelUpdate(BaseModel):
    name: str | None = None
    api_base: str | None = None
    model: str | None = None
    api_key: str | None = None
    provider: Provider | None = None
    thinking_effort: ThinkingEffort | None = None
    max_tokens: int | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    enabled: bool | None = None
    is_default: bool | None = None

    @field_validator("max_tokens")
    @classmethod
    def _check_max_tokens(cls, value: int | None) -> int | None:
        if value is None:
            return None
        return _validate_max_tokens(value)

    @field_validator("name", "model")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("api_base")
    @classmethod
    def _optional_base(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().rstrip("/")
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError("api_base must start with http:// or https://")
        return value
