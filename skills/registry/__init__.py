from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

import shutil

from config import PROJECT_ROOT, data_dir, ensure_data_layout

SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SkillMeta(BaseModel):
    name: str
    description: str = ""
    when_to_use: str = ""
    scripts: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)
    updated_at: str = ""


class SkillDetail(SkillMeta):
    body: str = ""
    raw: str = ""


class SkillWrite(BaseModel):
    name: str
    description: str = ""
    when_to_use: str = ""
    body: str = ""
    scripts: dict[str, str] = Field(default_factory=dict)
    resources: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        value = value.strip()
        if not SKILL_NAME_RE.fullmatch(value):
            raise ValueError(
                "skill name must be a lowercase slug (e.g. 'browser-research')"
            )
        return value


class SkillUpdate(BaseModel):
    description: str | None = None
    when_to_use: str | None = None
    body: str | None = None


BUILTIN_PACKAGES_DIR = PROJECT_ROOT / "skills" / "packages"


def install_builtin_skills() -> None:
    """Copy shipped skill packages into DATA_DIR/skills when missing."""
    root = skills_root()
    if not BUILTIN_PACKAGES_DIR.is_dir():
        return
    for source in sorted(BUILTIN_PACKAGES_DIR.iterdir()):
        if not source.is_dir() or not (source / "SKILL.md").is_file():
            continue
        target = root / source.name
        if target.exists():
            continue
        try:
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        except OSError:
            continue


def skills_root() -> Path:
    ensure_data_layout()
    root = data_dir() / "skills"
    root.mkdir(parents=True, exist_ok=True)
    return root


def skill_dir(name: str) -> Path:
    if not SKILL_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid skill name: {name}")
    return skills_root() / name


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        lines = text.splitlines()
        if lines and lines[0].strip() == "---":
            end = None
            for index in range(1, len(lines)):
                if lines[index].strip() == "---":
                    end = index
                    break
            if end is not None:
                for line in lines[1:end]:
                    if ":" in line:
                        key, value = line.split(":", 1)
                        meta[key.strip()] = value.strip().strip('"').strip("'")
                body = "\n".join(lines[end + 1 :]).strip()
    meta.setdefault("name", fallback_name)
    return meta, body


def _list_files(base: Path) -> list[str]:
    if not base.is_dir():
        return []
    return sorted(
        path.relative_to(base).as_posix()
        for path in base.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix != ".pyc"
    )


def _read_skill(name: str) -> SkillDetail:
    base = skill_dir(name)
    skill_md = base / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"skill not found: {name}")
    raw = skill_md.read_text(encoding="utf-8", errors="replace")
    meta, body = _parse_frontmatter(raw, name)
    return SkillDetail(
        name=name,
        description=meta.get("description", ""),
        when_to_use=meta.get("when_to_use", ""),
        scripts=_list_files(base / "scripts"),
        resources=_list_files(base / "resources"),
        updated_at=datetime.fromtimestamp(
            skill_md.stat().st_mtime, tz=timezone.utc
        ).isoformat(),
        body=body,
        raw=raw,
    )


def list_skills() -> list[SkillMeta]:
    install_builtin_skills()
    items: list[SkillMeta] = []
    root = skills_root()
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not (child / "SKILL.md").is_file():
            continue
        if not SKILL_NAME_RE.fullmatch(child.name):
            continue
        try:
            detail = _read_skill(child.name)
        except (OSError, ValueError):
            continue
        items.append(
            SkillMeta(
                name=detail.name,
                description=detail.description,
                when_to_use=detail.when_to_use,
                scripts=detail.scripts,
                resources=detail.resources,
                updated_at=detail.updated_at,
            )
        )
    return items


def get_skill(name: str) -> SkillDetail:
    install_builtin_skills()
    return _read_skill(name)


def _write_text(base: Path, relative: str, content: str) -> None:
    directory = (relative.split("/", 1)[0]) if "/" in relative else ""
    if any(part in ("..", "") for part in Path(relative).parts) or Path(relative).is_absolute():
        raise ValueError(f"invalid skill file path: {relative}")
    if directory not in ("scripts", "resources"):
        relative = f"scripts/{relative}"
    target = (base / relative).resolve()
    if not target.is_relative_to(base.resolve()):
        raise ValueError(f"invalid skill file path: {relative}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def create_skill(payload: SkillWrite | dict[str, Any]) -> SkillDetail:
    if isinstance(payload, dict):
        payload = SkillWrite.model_validate(payload)
    base = skill_dir(payload.name)
    if (base / "SKILL.md").exists():
        raise ValueError(f"skill already exists: {payload.name}")
    base.mkdir(parents=True, exist_ok=True)
    (base / "scripts").mkdir(exist_ok=True)
    (base / "resources").mkdir(exist_ok=True)
    for relative, content in payload.scripts.items():
        rel = relative if relative.startswith("scripts/") else f"scripts/{relative}"
        _write_text(base, rel, content)
    for relative, content in payload.resources.items():
        rel = relative if relative.startswith("resources/") else f"resources/{relative}"
        _write_text(base, rel, content)
    frontmatter = (
        "---\n"
        f"name: {payload.name}\n"
        f"description: {payload.description}\n"
        f"when_to_use: {payload.when_to_use}\n"
        "---\n\n"
        f"{payload.body.strip()}\n"
    )
    (base / "SKILL.md").write_text(frontmatter, encoding="utf-8")
    return get_skill(payload.name)


def update_skill(name: str, payload: SkillUpdate | dict[str, Any]) -> SkillDetail:
    if isinstance(payload, dict):
        payload = SkillUpdate.model_validate(payload)
    current = get_skill(name)
    new = SkillWrite(
        name=name,
        description=(
            payload.description
            if payload.description is not None
            else current.description
        ),
        when_to_use=(
            payload.when_to_use if payload.when_to_use is not None else current.when_to_use
        ),
        body=payload.body if payload.body is not None else current.body,
    )
    base = skill_dir(name)
    frontmatter = (
        "---\n"
        f"name: {new.name}\n"
        f"description: {new.description}\n"
        f"when_to_use: {new.when_to_use}\n"
        "---\n\n"
        f"{new.body.strip()}\n"
    )
    (base / "SKILL.md").write_text(frontmatter, encoding="utf-8")
    return get_skill(name)


def delete_skill(name: str) -> None:
    base = skill_dir(name)
    if not base.exists():
        raise FileNotFoundError(f"skill not found: {name}")
    import shutil

    shutil.rmtree(base)


def catalog_text() -> str:
    items = list_skills()
    if not items:
        return "None."
    lines = []
    for item in items:
        when = f" — use when: {item.when_to_use}" if item.when_to_use else ""
        lines.append(f"- {item.name}: {item.description}{when}")
    return "\n".join(lines)


def read_skill_file(name: str, path: str) -> str:
    install_builtin_skills()
    base = skill_dir(name)
    if not (base / "SKILL.md").is_file():
        raise FileNotFoundError(f"skill not found: {name}")
    target = (base / path).resolve()
    if not target.is_relative_to(base.resolve()):
        raise ValueError(f"path escapes skill directory: {path}")
    if not target.is_file():
        raise FileNotFoundError(f"skill file not found: {path}")
    text = target.read_text(encoding="utf-8", errors="replace")
    return text[:20000]
