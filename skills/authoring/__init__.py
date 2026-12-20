from __future__ import annotations

from typing import Any

from skills import registry


def create_skill(
    *,
    name: str,
    description: str,
    when_to_use: str,
    body: str,
    scripts: dict[str, str] | None = None,
    resources: dict[str, str] | None = None,
) -> registry.SkillDetail:
    payload: dict[str, Any] = {
        "name": name,
        "description": description,
        "when_to_use": when_to_use,
        "body": body,
        "scripts": scripts or {},
        "resources": resources or {},
    }
    return registry.create_skill(payload)
