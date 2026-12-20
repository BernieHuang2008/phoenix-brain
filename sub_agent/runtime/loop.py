from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any

from ai import billing
from ai.client import chat_completion_message
from ai.models import ModelConfig
from ai.prompts import load_prompt, render_template
from ai.store import get_default_model, get_model
from config import data_dir
from sessions import mailbox
from sessions import store as session_store
from sessions.models import AgentMeta, SessionMeta, utc_now
from sub_agent.definition.naming import agent_display_name
from sub_agent.isolation import service as isolation_service
from tools.builtin import build_default_registry
from tools.leader import build_leader_registry
from tools.registry import ToolContext

AGENT_SYSTEM_PROMPT_PATH = "sub_agent/runtime/prompts/agent_system.md"
LEADER_SYSTEM_PROMPT_PATH = "dispatch/prompts/task_leader_system.md"


def _messages_path(session_id: str, agent_id: str) -> Path:
    return session_store.agent_dir(session_id, agent_id) / "messages.json"


def _load_messages(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return raw if isinstance(raw, list) else []


def _save_messages(path: Path, messages: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(messages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def _repair_dangling_tool_calls(
    messages: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], bool]:
    """Insert missing tool results after assistant tool_calls.

    A service restart, cancel, or timeout can interrupt a run after the
    assistant tool_calls message was saved but before its tool result was
    appended. OpenAI/DeepSeek-compatible APIs reject that history with 400.
    """
    repaired: list[dict[str, Any]] = []
    changed = False
    total = len(messages)
    index = 0
    while index < total:
        message = messages[index]
        repaired.append(message)
        tool_calls = (
            message.get("tool_calls")
            if isinstance(message, dict) and message.get("role") == "assistant"
            else None
        )
        if isinstance(tool_calls, list) and tool_calls:
            call_ids: list[str] = []
            call_names: dict[str, str] = {}
            for call in tool_calls:
                if not isinstance(call, dict) or not call.get("id"):
                    continue
                call_id = str(call["id"])
                call_ids.append(call_id)
                function = call.get("function") if isinstance(call.get("function"), dict) else {}
                call_names[call_id] = str(function.get("name") or "tool")
            cursor = index + 1
            seen: set[str] = set()
            while (
                cursor < total
                and isinstance(messages[cursor], dict)
                and messages[cursor].get("role") == "tool"
            ):
                repaired.append(messages[cursor])
                tool_call_id = messages[cursor].get("tool_call_id")
                if tool_call_id:
                    seen.add(str(tool_call_id))
                cursor += 1
            for call_id in call_ids:
                if call_id in seen:
                    continue
                repaired.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": call_names.get(call_id, "tool"),
                        "content": (
                            "Error: tool call was interrupted before returning a result "
                            "(service restart, cancel, or timeout). Re-check the workspace "
                            "and current state before continuing; do not assume this tool "
                            "succeeded."
                        ),
                    }
                )
                changed = True
            index = cursor
        else:
            index += 1
    return repaired, changed


def _load_expertise(expertise_id: str | None) -> str:
    if not expertise_id:
        return "None."
    base = data_dir() / "expertise" / expertise_id
    for name in ("expertise.md", "README.md"):
        path = base / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            return text[:8000] if text else "None."
    return f"Expertise '{expertise_id}' (no expertise.md found)."


def _expertise_catalog() -> str:
    from memory import expertise

    return expertise.catalog_text()


def _skills_catalog() -> str:
    from skills import loader

    return loader.catalog_text()


def _format_docker_config(meta: AgentMeta, workspace: Path) -> str:
    env = meta.environment if isinstance(meta.environment, dict) else None
    if not env:
        return "\n".join(
            [
                f"Container name: phoenix_brain_agent_{meta.id}",
                "Image: ubuntu:24.04 (default baseline)",
                f"Workspace: {workspace} (mounted as /workspace, rw)",
                "Tmpfs: /tmp (writable)",
                "Packages: (none preinstalled beyond base image)",
                "Package install: allowed (root, apt, network enabled)",
                "Extra mounts: none",
            ]
        )
    image = env.get("image") or "ubuntu:24.04"
    packages = env.get("packages") or []
    mounts = env.get("mounts") or []
    tmpfs = env.get("tmpfs") or ["/tmp"]
    mount_lines = []
    for mount in mounts:
        if isinstance(mount, dict):
            mount_lines.append(
                f"{mount.get('host')} -> {mount.get('container')} ({mount.get('mode', 'ro')})"
            )
    env_vars = env.get("env") or {}
    container_name = env.get("container_name") or f"phoenix_brain_agent_{meta.id}"
    lines = [
        f"Container name: {container_name}",
        f"Image: {image}",
        f"Dockerfile: {env.get('dockerfile') or '(none)'}",
        f"Packages: {', '.join(str(p) for p in packages) if packages else '(none)'}",
        f"Mounts: {'; '.join(mount_lines) if mount_lines else '(workspace only)'}",
        f"Tmpfs: {', '.join(str(t) for t in tmpfs)}",
        f"Network: {'enabled' if env.get('network', True) else 'disabled'}",
        f"Package install allowed: {bool(env.get('allow_package_install', True))}",
    ]
    resources = env.get("resources") or {}
    if resources:
        lines.append(
            "Resources: "
            + ", ".join(f"{k}={v}" for k, v in resources.items())
        )
    if env_vars:
        lines.append(
            "Env: " + ", ".join(f"{key}={value}" for key, value in env_vars.items())
        )
    return "\n".join(lines)


def _build_leader_prompt(
    meta: AgentMeta, session: SessionMeta, workspace: Path
) -> str:
    template = load_prompt(LEADER_SYSTEM_PROMPT_PATH)
    roadmap = session_store.get_roadmap(session.id)
    agents = session_store.list_agent_summaries(session.id)
    roadmap_text = json.dumps(
        [
            {
                "id": node.id,
                "title": node.title,
                "description": node.description,
                "status": node.status,
                "depends_on": node.depends_on,
                "agent_ids": node.agent_ids,
            }
            for node in roadmap.nodes
        ],
        ensure_ascii=False,
        indent=2,
    )
    agents_text = json.dumps(
        [
            {
                "agent_id": a.id,
                "display_name": a.display_name,
                "role": a.role,
                "status": a.status,
                "node_id": a.node_id,
            }
            for a in agents
            if a.role != "leader"
        ],
        ensure_ascii=False,
        indent=2,
    )
    return render_template(
        template,
        {
            "LEADER_DISPLAY_NAME": agent_display_name(meta.expert_name, meta.id),
            "LEADER_ID": meta.id,
            "SESSION_ID": session.id,
            "SESSION_TITLE": session.title,
            "SESSION_GOAL": session.goal or "(no description)",
            "WORKSPACE": str(workspace),
            "ROADMAP": roadmap_text or "[]",
            "AGENTS": agents_text or "[]",
            "EXPERTISE_CATALOG": _expertise_catalog(),
            "SKILLS_CATALOG": _skills_catalog(),
        },
    )


def _build_system_prompt(
    meta: AgentMeta, session: SessionMeta, workspace: Path
) -> str:
    if meta.role == "leader":
        return _build_leader_prompt(meta, session, workspace)
    template = load_prompt(AGENT_SYSTEM_PROMPT_PATH)
    return render_template(
        template,
        {
            "AGENT_DISPLAY_NAME": agent_display_name(meta.expert_name, meta.id),
            "AGENT_ID": meta.id,
            "AGENT_ROLE": meta.role,
            "SESSION_TITLE": session.title,
            "SESSION_GOAL": session.goal or "(no description)",
            "SESSION_ID": session.id,
            "WORKSPACE": str(workspace),
            "DOCKER_CONFIG": _format_docker_config(meta, workspace),
            "SKILLS": _skills_catalog(),
            "EXPERTISE": _load_expertise(meta.expertise_id),
        },
    )


def _resolve_model(meta: AgentMeta, model_id: str | None) -> ModelConfig:
    chosen = model_id or meta.model_id
    if chosen:
        return get_model(chosen)
    return get_default_model()


def _ensure_tool_call_ids(tool_calls: list[dict[str, Any]]) -> None:
    for call in tool_calls:
        if not call.get("id"):
            call["id"] = f"call_{uuid.uuid4().hex[:12]}"
        function = call.get("function")
        if isinstance(function, dict):
            arguments = function.get("arguments")
            if arguments is None:
                function["arguments"] = "{}"
            elif not isinstance(arguments, str):
                function["arguments"] = json.dumps(arguments, ensure_ascii=False)


def _notify_parent(meta: AgentMeta, event_type: str, **fields: Any) -> None:
    if not meta.parent_agent_id:
        return
    try:
        mailbox.append_event(
            meta.session_id,
            meta.parent_agent_id,
            {
                "type": event_type,
                "agent_id": meta.id,
                "node_id": meta.node_id,
                **fields,
            },
        )
    except Exception:  # noqa: BLE001
        pass


def _max_rounds_reached(session_id: str, agent_id: str, limit: int) -> str:
    now = utc_now()
    try:
        meta = session_store.get_agent_meta(session_id, agent_id)
    except FileNotFoundError:
        meta = None
    message = f"已达到最大轮次限制（{limit} 轮），已退出，等待负责人决定是否重启。"
    session_store.append_agent_transcript(
        session_id,
        agent_id,
        {
            "type": "max_rounds",
            "content": message,
            "max_rounds": limit,
            "timestamp": now,
        },
    )
    session_store.set_agent_status(session_id, agent_id, "max_rounds")
    session_store.append_session_transcript(
        session_id,
        {
            "type": "agent_max_rounds",
            "content": f"max_rounds={limit}",
            "agent_id": agent_id,
            "max_rounds": limit,
            "timestamp": now,
        },
    )
    if meta is not None:
        _notify_parent(meta, "max_rounds", max_rounds=limit, status="max_rounds")
    return "max_rounds"


def _fail(session_id: str, agent_id: str, message: str) -> str:
    now = utc_now()
    try:
        meta = session_store.get_agent_meta(session_id, agent_id)
    except FileNotFoundError:
        meta = None
    session_store.append_agent_transcript(
        session_id,
        agent_id,
        {"type": "error", "content": message, "timestamp": now},
    )
    session_store.set_agent_status(session_id, agent_id, "failed")
    session_store.append_session_transcript(
        session_id,
        {
            "type": "agent_error",
            "content": message,
            "agent_id": agent_id,
            "timestamp": now,
        },
    )
    if meta is not None:
        _notify_parent(meta, "failed", error=message, status="failed")
    return "failed"


async def run_agent_turn(
    session_id: str,
    agent_id: str,
    *,
    new_user_messages: list[str] | None = None,
    model_id: str | None = None,
    max_steps: int | None = None,
) -> str:
    meta = isolation_service.ensure_agent_environment(
        session_store.get_agent_meta(session_id, agent_id)
    )
    session = session_store.get_session(session_id)
    workspace = session_store.session_dir(session_id) / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)

    try:
        config = _resolve_model(meta, model_id)
    except Exception as exc:  # noqa: BLE001
        return _fail(session_id, agent_id, f"model configuration error: {exc}")

    try:
        container_info = await asyncio.to_thread(
            isolation_service.ensure_agent_container, session_id, agent_id
        )
    except Exception as exc:  # noqa: BLE001
        return _fail(session_id, agent_id, f"container setup failed: {exc}")

    messages_path = _messages_path(session_id, agent_id)
    messages = _load_messages(messages_path)
    if messages:
        messages, repaired = _repair_dangling_tool_calls(messages)
        if repaired:
            _save_messages(messages_path, messages)
            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "warning",
                    "content": (
                        "检测到上次运行在工具调用返回前中断，已自动补全缺失的工具结果并继续。"
                    ),
                    "timestamp": utc_now(),
                },
            )

    if not messages:
        messages = [
            {
                "role": "system",
                "content": _build_system_prompt(meta, session, workspace),
            }
        ]
        if not new_user_messages:
            initial = (
                f"Start working on this task: {session.title}\n"
                f"Goal: {session.goal or 'Complete the task described above.'}"
            )
            new_user_messages = [initial]
            now = utc_now()
            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {"type": "user_message", "content": initial, "timestamp": now},
            )
            session_store.append_session_transcript(
                session_id,
                {
                    "type": "agent_message",
                    "content": initial,
                    "agent_id": agent_id,
                    "timestamp": now,
                },
            )

    if new_user_messages:
        for text in new_user_messages:
            messages.append({"role": "user", "content": text})
        _save_messages(messages_path, messages)

    current = session_store.get_agent_meta(session_id, agent_id)
    if not new_user_messages and current.status in (
        "paused",
        "failed",
        "waiting_input",
        "waiting_human",
        "max_rounds",
        "cancelled",
    ):
        return current.status

    if current.status != "working":
        session_store.set_agent_status(session_id, agent_id, "working")
    if meta.role == "leader":
        live_session = session_store.get_session(session_id)
        if live_session.status == "waiting_human":
            session_store.set_session_status(session_id, "active")

    if meta.role == "leader":
        registry = build_leader_registry()
    else:
        registry = build_default_registry()
    tool_definitions = registry.definitions()
    tool_context = ToolContext(
        session_id=session_id,
        agent_id=agent_id,
        workspace=workspace,
        container_name=container_info.name,
    )
    if meta.role == "leader":
        steps_limit: int | None = None
    else:
        configured = max_steps if max_steps is not None else meta.max_rounds
        if configured is None:
            configured = 25
        steps_limit = max(1, int(configured))

    supervision_reminders = 0
    step_count = 0

    while True:
        if steps_limit is not None and step_count >= steps_limit:
            return _max_rounds_reached(session_id, agent_id, steps_limit)
        step_count += 1
        current = session_store.get_agent_meta(session_id, agent_id)
        if current.status in ("paused", "waiting_human", "waiting_input", "max_rounds"):
            return current.status

        try:
            reply = await chat_completion_message(
                config, messages, tools=tool_definitions
            )
        except Exception as exc:  # noqa: BLE001
            return _fail(session_id, agent_id, f"model call failed: {exc}")

        billing.record_usage(session_id, agent_id, config, reply)

        reasoning = reply.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning.strip():
            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "thinking",
                    "content": reasoning.strip(),
                    "timestamp": utc_now(),
                },
            )

        content = reply.get("content")
        content = content if isinstance(content, str) else ""
        raw_tool_calls = reply.get("tool_calls")
        tool_calls: list[dict[str, Any]] = (
            [call for call in raw_tool_calls if isinstance(call, dict)]
            if isinstance(raw_tool_calls, list)
            else []
        )
        _ensure_tool_call_ids(tool_calls)

        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": content,
        }
        if tool_calls:
            assistant_message["tool_calls"] = tool_calls
        messages.append(assistant_message)

        if not tool_calls:
            if not content.strip():
                return _fail(
                    session_id, agent_id, "model returned an empty final response"
                )
            if meta.role == "leader" and supervision_reminders < 2:
                active = [
                    item
                    for item in session_store.list_agents(session_id)
                    if item.id != agent_id
                    and item.status in ("working", "idle", "waiting_input")
                ]
                if active:
                    session_store.append_agent_transcript(
                        session_id,
                        agent_id,
                        {
                            "type": "assistant_message",
                            "content": content,
                            "timestamp": utc_now(),
                        },
                    )
                    names = ", ".join(
                        agent_display_name(a.expert_name, a.id) for a in active
                    )
                    reminder = (
                        "Supervision reminder: these sub-agents are still active or "
                        f"waiting for guidance: {names}. Do not finish yet. Call "
                        "get_session_state and wait_for_events (or send_message / "
                        "revise_roadmap) until every required node is done, failed, "
                        "or waiting on the human."
                    )
                    messages.append({"role": "user", "content": reminder})
                    _save_messages(messages_path, messages)
                    supervision_reminders += 1
                    continue

            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "assistant_message",
                    "content": content,
                    "timestamp": utc_now(),
                },
            )
            _save_messages(messages_path, messages)
            session_store.set_agent_status(session_id, agent_id, "done")
            session_store.append_session_transcript(
                session_id,
                {
                    "type": "agent_finished",
                    "content": content[:400],
                    "agent_id": agent_id,
                    "timestamp": utc_now(),
                },
            )
            if meta.role == "leader":
                session_store.set_session_status(session_id, "done")
                session_store.save_final_reply(session_id, content, agent_id=agent_id)
                from memory import reflection

                reflection.schedule_reflection(session_id, meta.model_id)
            _notify_parent(meta, "completed", summary=content[:4000], status="done")
            return "done"

        if content.strip():
            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "assistant_message",
                    "content": content,
                    "timestamp": utc_now(),
                },
            )
        _save_messages(messages_path, messages)

        for call in tool_calls:
            function = call.get("function") if isinstance(call.get("function"), dict) else {}
            name = str(function.get("name") or "")  # type: ignore[union-attr]
            raw_args = function.get("arguments") or "{}"  # type: ignore[union-attr]
            call_id = str(call["id"])

            parsed_args: dict[str, Any] = {}
            parse_error: str | None = None
            try:
                if isinstance(raw_args, str):
                    candidate = json.loads(raw_args) if raw_args.strip() else {}
                else:
                    candidate = raw_args
                if not isinstance(candidate, dict):
                    raise ValueError("arguments must be a JSON object")
                parsed_args = candidate
            except Exception as exc:  # noqa: BLE001
                parse_error = str(exc)

            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "tool_call",
                    "content": name,
                    "tool": name,
                    "args": parsed_args if parse_error is None else raw_args,
                    "tool_call_id": call_id,
                    "timestamp": utc_now(),
                },
            )

            if parse_error is not None:
                result = f"Error: invalid tool arguments: {parse_error}"
            else:
                result = await registry.execute(name, parsed_args, tool_context)

            session_store.append_agent_transcript(
                session_id,
                agent_id,
                {
                    "type": "tool_result",
                    "content": result,
                    "tool": name,
                    "tool_call_id": call_id,
                    "timestamp": utc_now(),
                },
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": result,
                }
            )

        _save_messages(messages_path, messages)
