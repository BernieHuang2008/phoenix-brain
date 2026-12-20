from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

from config import data_dir, ensure_data_layout
from sub_agent.definition.merge import EnvironmentSpec
from sub_agent.definition.naming import classify_expertise_name, validate_expertise_name


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExpertiseMeta(BaseModel):
    id: str
    name: str
    description: str = ""
    kind: str = "domain"
    tags: list[str] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
    project: str | None = None
    created_at: str
    updated_at: str


class ExpertiseDetail(ExpertiseMeta):
    guide: str = ""
    environment: dict[str, Any] | None = None


class ExpertiseCreate(BaseModel):
    id: str
    name: str | None = None
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
    project: str | None = None
    guide: str = ""
    environment: dict[str, Any] | None = None

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return validate_expertise_name(value.strip())


class ExpertiseUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    triggers: list[str] | None = None
    project: str | None = None
    guide: str | None = None
    environment: dict[str, Any] | None = None


def _expertise_root() -> Path:
    ensure_data_layout()
    root = data_dir() / "expertise"
    root.mkdir(parents=True, exist_ok=True)
    return root


def expertise_dir(expertise_id: str) -> Path:
    validate_expertise_name(expertise_id)
    return _expertise_root() / expertise_id


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _meta_path(expertise_id: str) -> Path:
    return expertise_dir(expertise_id) / "meta.json"


def _guide_path(expertise_id: str) -> Path:
    return expertise_dir(expertise_id) / "expertise.md"


def _env_path(expertise_id: str) -> Path:
    return expertise_dir(expertise_id) / "env.json"


def _read_meta(expertise_id: str) -> ExpertiseMeta | None:
    path = _meta_path(expertise_id)
    if not path.is_file():
        return None
    try:
        return ExpertiseMeta.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def _write_meta(meta: ExpertiseMeta) -> None:
    _atomic_write(
        _meta_path(meta.id),
        json.dumps(meta.model_dump(), ensure_ascii=False, indent=2) + "\n",
    )


def _write_env(expertise_id: str, environment: dict[str, Any] | None) -> None:
    path = _env_path(expertise_id)
    if environment is None:
        if path.exists():
            path.unlink()
        return
    try:
        spec = EnvironmentSpec.model_validate(environment)
    except ValueError as exc:
        raise ValueError(f"invalid expertise environment: {exc}") from exc
    _atomic_write(
        path,
        json.dumps(
            spec.model_dump(exclude_none=True), ensure_ascii=False, indent=2
        )
        + "\n",
    )


def _meta_from_legacy(expertise_id: str) -> ExpertiseMeta | None:
    guide_path = _guide_path(expertise_id)
    if not guide_path.is_file():
        return None
    text = guide_path.read_text(encoding="utf-8", errors="replace").strip()
    first = next((line.strip("# ").strip() for line in text.splitlines() if line.strip()), expertise_id)
    now = utc_now()
    kind = classify_expertise_name(expertise_id)
    return ExpertiseMeta(
        id=expertise_id,
        name=expertise_id,
        description=first[:160],
        kind=kind,
        tags=[],
        triggers=[],
        project=expertise_id[2:] if kind == "project" else None,
        created_at=now,
        updated_at=now,
    )


def list_expertise(
    *, query: str | None = None, project: str | None = None
) -> list[ExpertiseMeta]:
    items: list[ExpertiseMeta] = []
    for child in sorted(_expertise_root().iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            validate_expertise_name(child.name)
        except ValueError:
            continue
        meta = _read_meta(child.name) or _meta_from_legacy(child.name)
        if meta is None:
            continue
        items.append(meta)
    if project:
        items = [
            item
            for item in items
            if item.project == project or item.id == f"P_{project}"
        ]
    if query:
        needle = query.lower().strip()
        if needle:
            matched: list[ExpertiseMeta] = []
            for item in items:
                haystack = " ".join(
                    [
                        item.id,
                        item.name,
                        item.description,
                        " ".join(item.tags),
                        " ".join(item.triggers),
                        item.project or "",
                    ]
                ).lower()
                if needle in haystack:
                    matched.append(item)
            items = matched
    return items


def get_expertise(expertise_id: str) -> ExpertiseDetail:
    meta = _read_meta(expertise_id) or _meta_from_legacy(expertise_id)
    if meta is None:
        raise FileNotFoundError(f"expertise not found: {expertise_id}")
    guide = ""
    guide_path = _guide_path(expertise_id)
    if guide_path.is_file():
        guide = guide_path.read_text(encoding="utf-8", errors="replace").strip()
    environment: dict[str, Any] | None = None
    env_path = _env_path(expertise_id)
    if env_path.is_file():
        try:
            environment = json.loads(env_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            environment = None
    return ExpertiseDetail(**meta.model_dump(), guide=guide, environment=environment)


def create_expertise(payload: ExpertiseCreate | dict[str, Any]) -> ExpertiseDetail:
    if isinstance(payload, dict):
        payload = ExpertiseCreate.model_validate(payload)
    if _meta_path(payload.id).exists() or _guide_path(payload.id).exists():
        raise ValueError(f"expertise already exists: {payload.id}")
    now = utc_now()
    kind = classify_expertise_name(payload.id)
    meta = ExpertiseMeta(
        id=payload.id,
        name=payload.name or payload.id,
        description=payload.description,
        kind=kind,
        tags=payload.tags,
        triggers=payload.triggers,
        project=payload.project or (payload.id[2:] if kind == "project" else None),
        created_at=now,
        updated_at=now,
    )
    expertise_dir(payload.id).mkdir(parents=True, exist_ok=True)
    _write_meta(meta)
    _atomic_write(_guide_path(payload.id), payload.guide.strip() + "\n")
    _write_env(payload.id, payload.environment)
    _refresh_index()
    return get_expertise(payload.id)


def update_expertise(
    expertise_id: str, payload: ExpertiseUpdate | dict[str, Any]
) -> ExpertiseDetail:
    if isinstance(payload, dict):
        payload = ExpertiseUpdate.model_validate(payload)
    current = get_expertise(expertise_id)
    meta = ExpertiseMeta(
        id=current.id,
        name=payload.name if payload.name is not None else current.name,
        description=(
            payload.description
            if payload.description is not None
            else current.description
        ),
        kind=current.kind,
        tags=payload.tags if payload.tags is not None else current.tags,
        triggers=payload.triggers if payload.triggers is not None else current.triggers,
        project=payload.project if payload.project is not None else current.project,
        created_at=current.created_at,
        updated_at=utc_now(),
    )
    _write_meta(meta)
    if payload.guide is not None:
        _atomic_write(_guide_path(expertise_id), payload.guide.strip() + "\n")
    if payload.environment is not None:
        _write_env(expertise_id, payload.environment)
    _refresh_index()
    return get_expertise(expertise_id)


def delete_expertise(expertise_id: str) -> None:
    path = expertise_dir(expertise_id)
    if not path.exists():
        raise FileNotFoundError(f"expertise not found: {expertise_id}")
    import shutil

    shutil.rmtree(path)
    _refresh_index()


def _refresh_index() -> None:
    try:
        from memory import index

        index.rebuild_expertise_index()
    except Exception:  # noqa: BLE001
        pass


def catalog_text() -> str:
    items = list_expertise()
    if not items:
        return "None."
    lines = []
    for item in items:
        tags = ", ".join(item.tags) if item.tags else "-"
        lines.append(
            f"- {item.id} ({item.kind}): {item.description or item.name} [tags: {tags}]"
        )
    return "\n".join(lines)
