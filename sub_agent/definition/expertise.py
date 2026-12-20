from __future__ import annotations

import json
from pathlib import Path

from config import data_dir
from sub_agent.definition.merge import EnvironmentSpec


def expertise_dir(expertise_id: str) -> Path:
    return data_dir() / "expertise" / expertise_id


def load_expertise_environment(expertise_id: str | None) -> EnvironmentSpec | None:
    if not expertise_id:
        return None
    base = expertise_dir(expertise_id)
    env_file = base / "env.json"
    if not env_file.is_file():
        return None
    raw = json.loads(env_file.read_text(encoding="utf-8"))
    spec = EnvironmentSpec.model_validate(raw)
    if spec.dockerfile:
        dockerfile = Path(spec.dockerfile).expanduser()
        if not dockerfile.is_absolute():
            dockerfile = (base / dockerfile).resolve()
        if not dockerfile.is_relative_to(data_dir().resolve()):
            raise ValueError(f"expertise dockerfile outside data dir: {dockerfile}")
        if not dockerfile.is_file():
            raise FileNotFoundError(f"expertise dockerfile not found: {dockerfile}")
        spec.dockerfile = str(dockerfile)
    return spec
