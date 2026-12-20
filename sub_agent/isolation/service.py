from __future__ import annotations

from ai.skill_env import get_skill_env
from config import container_cleanup_on_exit
from sub_agent.definition.expertise import load_expertise_environment
from sub_agent.definition.merge import (
    EffectiveRuntimeSpec,
    EnvironmentOverride,
    merge_runtime_spec,
)
from sub_agent.isolation import docker as docker_ops
from sessions import store as session_store
from sessions.models import AgentMeta, utc_now


def resolve_agent_spec(meta: AgentMeta) -> EffectiveRuntimeSpec:
    if isinstance(meta.environment, dict) and meta.environment:
        try:
            return EffectiveRuntimeSpec.model_validate(meta.environment)
        except ValueError:
            pass
    workspace = session_store.session_dir(meta.session_id) / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    expertise_env = load_expertise_environment(meta.expertise_id)
    spec = merge_runtime_spec(
        agent_id=meta.id,
        session_id=meta.session_id,
        workspace_host=str(workspace),
        expertise=expertise_env,
        override=EnvironmentOverride(),
    )
    return spec


def ensure_agent_environment(meta: AgentMeta) -> AgentMeta:
    if isinstance(meta.environment, dict) and meta.environment:
        try:
            EffectiveRuntimeSpec.model_validate(meta.environment)
            return meta
        except ValueError:
            pass
    spec = resolve_agent_spec(meta)
    meta.environment = spec.model_dump()
    meta.updated_at = utc_now()
    session_store.save_agent_meta(meta)
    session_store.append_session_transcript(
        meta.session_id,
        {
            "type": "environment_spec",
            "content": f"effective environment for {meta.id}",
            "agent_id": meta.id,
            "spec": spec.model_dump(),
            "timestamp": utc_now(),
        },
    )
    return meta


def _inject_open_code_env(meta: AgentMeta, spec: EffectiveRuntimeSpec) -> None:
    if meta.expertise_id != "open-code" and meta.expert_name != "open-code":
        return
    from ai.billing import detect_provider
    from ai.store import get_default_model, get_model

    try:
        config = get_model(meta.model_id) if meta.model_id else get_default_model()
    except Exception:  # noqa: BLE001
        return
    base = config.api_base.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if detect_provider(config) == "deepseek" and base == "https://api.deepseek.com":
        base = f"{base}/v1"
    spec.env.update(
        {
            "OPENCODE_API_BASE": base,
            "OPENCODE_API_KEY": config.api_key,
            "OPENCODE_MODEL_ID": config.model,
            "OPENCODE_PROVIDER_ID": "phoenix",
        }
    )


def ensure_agent_container(session_id: str, agent_id: str) -> docker_ops.ContainerInfo:
    meta = ensure_agent_environment(session_store.get_agent_meta(session_id, agent_id))
    spec = resolve_agent_spec(meta).model_copy(deep=True)
    spec.env = {**spec.env, **get_skill_env()}
    _inject_open_code_env(meta, spec)
    info = docker_ops.ensure_container(spec)
    if info.created:
        session_store.append_agent_transcript(
            session_id,
            agent_id,
            {
                "type": "container",
                "content": f"created {info.name} ({info.image})",
                "container_id": info.id,
                "container_name": info.name,
                "image": info.image,
                "timestamp": utc_now(),
            },
        )
        session_store.append_session_transcript(
            session_id,
            {
                "type": "container_created",
                "content": info.name,
                "agent_id": agent_id,
                "container_name": info.name,
                "timestamp": utc_now(),
            },
        )
    return info


def get_agent_container_info(
    session_id: str, agent_id: str
) -> docker_ops.ContainerInfo | None:
    meta = ensure_agent_environment(session_store.get_agent_meta(session_id, agent_id))
    spec = resolve_agent_spec(meta)
    return docker_ops.get_container_info(spec.container_name)


def remove_agent_container(session_id: str, agent_id: str) -> bool:
    meta = ensure_agent_environment(session_store.get_agent_meta(session_id, agent_id))
    spec = resolve_agent_spec(meta)
    return docker_ops.remove_container(spec.container_name)


def cleanup_agent_container(session_id: str, agent_id: str) -> bool:
    if not container_cleanup_on_exit():
        return False
    try:
        removed = remove_agent_container(session_id, agent_id)
    except Exception:  # noqa: BLE001
        return False
    if removed:
        try:
            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "container_removed",
                    "content": "container removed after agent exit",
                    "timestamp": utc_now(),
                },
            )
        except Exception:  # noqa: BLE001
            pass
    return removed
