from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from config import allowed_mount_roots, data_dir, ensure_data_layout


class Mount(BaseModel):
    host: str | None = None
    container: str
    mode: Literal["ro", "rw"] = "ro"


CONTAINER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


def default_container_name(agent_id: str) -> str:
    return f"phoenix_brain_agent_{agent_id}"


class ResourceSpec(BaseModel):
    memory_mb: int | None = Field(default=None, ge=64, le=65536)
    cpus: float | None = Field(default=None, gt=0, le=64)
    pids_limit: int | None = Field(default=None, ge=16, le=4096)


class ResourceLimits(BaseModel):
    memory_mb: int = 2048
    cpus: float = 2.0
    pids_limit: int = 512


class EnvironmentSpec(BaseModel):
    image: str = "ubuntu:24.04"
    dockerfile: str | None = None
    container_name: str | None = None
    packages: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    mounts: list[Mount] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    network: bool = True
    resources: ResourceSpec | None = None


class EnvironmentOverride(BaseModel):
    image: str | None = None
    dockerfile: str | None = None
    container_name: str | None = None
    packages: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    mounts: list[Mount] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    network: bool | None = None
    resources: ResourceSpec | None = None


class EffectiveRuntimeSpec(BaseModel):
    image: str
    dockerfile: str | None = None
    container_name: str
    packages: list[str]
    env: dict[str, str]
    mounts: list[Mount]
    tmpfs: list[str]
    skills: list[str]
    network: bool
    allow_package_install: bool
    workspace_host_path: str
    agent_uuid: str
    session_uuid: str
    resources: ResourceLimits = Field(default_factory=ResourceLimits)


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _validate_mount(mount: Mount, roots: list[Path] | None) -> Mount:
    if not mount.host:
        raise ValueError(f"mount for {mount.container} needs a host path")
    host = Path(mount.host).expanduser().resolve()
    if roots is not None and not any(
        host == root or host.is_relative_to(root) for root in roots
    ):
        raise ValueError(f"host path not allowed: {host}")
    return Mount(host=str(host), container=mount.container, mode=mount.mode)


def merge_runtime_spec(
    *,
    agent_id: str,
    session_id: str,
    workspace_host: str,
    expertise: EnvironmentSpec | None = None,
    override: EnvironmentOverride | None = None,
    roots: list[Path] | None = None,
) -> EffectiveRuntimeSpec:
    expertise = expertise or EnvironmentSpec()
    override = override or EnvironmentOverride()
    allowed = roots if roots is not None else allowed_mount_roots()

    image = override.image or expertise.image
    packages = _unique([*expertise.packages, *override.packages])
    env = {**expertise.env, **override.env}
    skills = _unique([*expertise.skills, *override.skills])

    by_container: dict[str, Mount] = {}
    for mount in [*expertise.mounts, *override.mounts]:
        if mount.container == "/workspace":
            continue
        validated = _validate_mount(mount, allowed)
        by_container[validated.container] = validated

    workspace_path = Path(workspace_host).expanduser().resolve()
    by_container["/workspace"] = Mount(
        host=str(workspace_path), container="/workspace", mode="rw"
    )
    ensure_data_layout()
    skills_path = (data_dir() / "skills").resolve()
    skills_path.mkdir(parents=True, exist_ok=True)
    by_container["/skills"] = Mount(
        host=str(skills_path), container="/skills", mode="ro"
    )
    cache_path = (data_dir() / "cache").resolve()
    cache_path.mkdir(parents=True, exist_ok=True)
    by_container["/cache"] = Mount(
        host=str(cache_path), container="/cache", mode="rw"
    )

    container_name = (
        override.container_name
        or expertise.container_name
        or default_container_name(agent_id)
    )
    if not CONTAINER_NAME_RE.fullmatch(container_name):
        raise ValueError(f"invalid container name: {container_name}")

    env["AGENT_UUID"] = agent_id
    env["SESSION_UUID"] = session_id

    limits = ResourceLimits()
    for source in (expertise.resources, override.resources):
        if source is not None:
            updates = source.model_dump(exclude_none=True)
            if updates:
                limits = ResourceLimits.model_validate({**limits.model_dump(), **updates})

    return EffectiveRuntimeSpec(
        image=image,
        dockerfile=override.dockerfile or expertise.dockerfile,
        container_name=container_name,
        packages=packages,
        env=env,
        mounts=list(by_container.values()),
        tmpfs=["/tmp"],
        skills=skills,
        network=True,
        allow_package_install=True,
        workspace_host_path=str(workspace_path),
        agent_uuid=agent_id,
        session_uuid=session_id,
        resources=limits,
    )
