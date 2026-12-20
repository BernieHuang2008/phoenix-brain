from __future__ import annotations

import hashlib
import math
import re
import tempfile
from pathlib import Path
from typing import Any

import docker
from docker.errors import BuildError, DockerException, ImageNotFound, NotFound
from pydantic import BaseModel

from sub_agent.definition.merge import EffectiveRuntimeSpec

PACKAGE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9+._-]*$")
_client: docker.DockerClient | None = None


class ContainerInfo(BaseModel):
    id: str
    name: str
    image: str
    status: str
    created: bool = False
    labels: dict[str, str] = {}


def get_client() -> docker.DockerClient:
    global _client
    if _client is None:
        try:
            client = docker.from_env()
            client.ping()
        except DockerException as exc:
            raise RuntimeError(f"Docker is not available: {exc}") from exc
        _client = client
    return _client


def _reset_client_for_tests() -> None:
    global _client
    _client = None


def _ensure_base_image(client: docker.DockerClient, image: str) -> str:
    try:
        client.images.get(image)
    except ImageNotFound:
        try:
            client.images.pull(image)
        except DockerException as exc:
            raise RuntimeError(f"failed to pull Docker image '{image}': {exc}") from exc
    return image


def _build_packages_image(
    client: docker.DockerClient, base_image: str, packages: list[str]
) -> str:
    for package in packages:
        if not PACKAGE_NAME_RE.fullmatch(package):
            raise RuntimeError(f"invalid package name in environment spec: {package}")
    dockerfile = (
        f"FROM {base_image}\n"
        "ENV DEBIAN_FRONTEND=noninteractive\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends "
        f"{' '.join(packages)} && rm -rf /var/lib/apt/lists/*\n"
    )
    digest = hashlib.sha256(dockerfile.encode("utf-8")).hexdigest()[:12]
    tag = f"phoenix_brain_env:{digest}"
    try:
        client.images.get(tag)
        return tag
    except ImageNotFound:
        pass
    try:
        with tempfile.TemporaryDirectory(prefix="phoenix_brain_build_") as tmp:
            (Path(tmp) / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            client.images.build(path=tmp, tag=tag, rm=True, forcerm=True)
    except BuildError as exc:
        raise RuntimeError(f"failed to build environment image: {exc}") from exc
    return tag


def _build_dockerfile_image(
    client: docker.DockerClient, dockerfile_path: str
) -> str:
    path = Path(dockerfile_path).expanduser().resolve()
    if not path.is_file():
        raise RuntimeError(f"dockerfile not found: {path}")
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()[:12]
    tag = f"phoenix_brain_dockerfile:{digest}"
    try:
        client.images.get(tag)
        return tag
    except ImageNotFound:
        pass
    try:
        client.images.build(
            path=str(path.parent),
            dockerfile=path.name,
            tag=tag,
            rm=True,
            forcerm=True,
        )
    except BuildError as exc:
        raise RuntimeError(f"failed to build Dockerfile image '{path}': {exc}") from exc
    return tag


def ensure_image(client: docker.DockerClient, spec: EffectiveRuntimeSpec) -> str:
    if spec.dockerfile:
        return _build_dockerfile_image(client, spec.dockerfile)
    if spec.packages:
        return _build_packages_image(client, spec.image, spec.packages)
    return _ensure_base_image(client, spec.image)


def _container_info(
    container: Any, image: str, *, created: bool = False
) -> ContainerInfo:
    container.reload()
    return ContainerInfo(
        id=container.id,
        name=container.name,
        image=image,
        status=container.status,
        created=created,
        labels=dict(container.labels or {}),
    )


def ensure_container(spec: EffectiveRuntimeSpec) -> ContainerInfo:
    client = get_client()
    name = spec.container_name
    try:
        existing = client.containers.get(name)
        if existing.status != "running":
            existing.start()
        image = existing.attrs.get("Config", {}).get("Image") or spec.image
        return _container_info(existing, image, created=False)
    except NotFound:
        pass

    image = ensure_image(client, spec)

    volumes: dict[str, dict[str, str]] = {}
    for mount in spec.mounts:
        if not mount.host:
            raise RuntimeError(f"mount '{mount.container}' has no host path")
        host = Path(mount.host).expanduser().resolve()
        if not host.exists():
            if mount.container == "/workspace":
                host.mkdir(parents=True, exist_ok=True)
            else:
                raise RuntimeError(f"host mount path does not exist: {host}")
        volumes[str(host)] = {"bind": mount.container, "mode": mount.mode}
    tmpfs = {path: "rw,size=512m" for path in spec.tmpfs}

    try:
        container = client.containers.run(
            image=image,
            command=["sleep", "infinity"],
            name=name,
            detach=True,
            working_dir="/workspace",
            environment=spec.env,
            volumes=volumes,
            tmpfs=tmpfs,
            labels={
                "phoenix_brain.managed": "true",
                "phoenix_brain.agent_id": spec.agent_uuid,
                "phoenix_brain.session_id": spec.session_uuid,
            },
            network_disabled=not spec.network,
            auto_remove=False,
            mem_limit=f"{spec.resources.memory_mb}m",
            nano_cpus=int(spec.resources.cpus * 1_000_000_000),
            pids_limit=spec.resources.pids_limit,
            security_opt=["no-new-privileges:true"],
            cap_drop=["NET_RAW", "MKNOD"],
        )
    except DockerException as exc:
        raise RuntimeError(f"failed to create container '{name}': {exc}") from exc
    return _container_info(container, image, created=True)


def get_container_info(name: str) -> ContainerInfo | None:
    client = get_client()
    try:
        container = client.containers.get(name)
    except NotFound:
        return None
    image = container.attrs.get("Config", {}).get("Image") or ""
    return _container_info(container, image, created=False)


def remove_container(name: str, *, force: bool = True) -> bool:
    client = get_client()
    try:
        container = client.containers.get(name)
    except NotFound:
        return False
    try:
        container.remove(force=force)
    except DockerException as exc:
        raise RuntimeError(f"failed to remove container '{name}': {exc}") from exc
    return True


def exec_in_container_sync(
    name: str, command: str, timeout: float = 30.0
) -> tuple[int, str, str, bool]:
    client = get_client()
    try:
        container = client.containers.get(name)
    except NotFound as exc:
        raise RuntimeError(f"container not found: {name}") from exc

    seconds = max(1, int(math.ceil(timeout)))
    wrapped = [
        "timeout",
        "-k",
        "5",
        f"{seconds}s",
        "bash",
        "-lc",
        f"umask 000; {command}",
    ]
    try:
        result = container.exec_run(
            wrapped,
            workdir="/workspace",
            demux=True,
        )
    except DockerException as exc:
        raise RuntimeError(f"failed to exec in container '{name}': {exc}") from exc

    if isinstance(result, tuple):
        exit_code, output = result
    else:
        exit_code, output = result.exit_code, result.output
    if isinstance(output, tuple):
        stdout_b, stderr_b = output
    else:
        stdout_b, stderr_b = output, b""
    stdout = (stdout_b or b"").decode("utf-8", errors="replace")
    stderr = (stderr_b or b"").decode("utf-8", errors="replace")
    timed_out = exit_code in (124, 137)
    return int(exit_code if exit_code is not None else -1), stdout, stderr, timed_out
