from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from sessions import mailbox, questions, store as session_store
from sessions.models import Roadmap, RoadmapNode, utc_now
from sub_agent.definition.expertise import load_expertise_environment
from sub_agent.definition.merge import (
    EnvironmentOverride,
    Mount,
    ResourceSpec,
    merge_runtime_spec,
)
from sub_agent.definition.mount_policy import is_whole_host_mount
from sub_agent.definition.naming import validate_expertise_name
from tools.builtin import build_default_registry
from tools.registry import Tool, ToolContext, ToolRegistry


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _state_payload(session_id: str) -> dict[str, Any]:
    session = session_store.get_session(session_id)
    roadmap = session_store.get_roadmap(session_id)
    agents = session_store.list_agent_summaries(session_id)
    pending_questions = questions.list_questions(session_id, status="pending")
    return {
        "session": {
            "id": session.id,
            "title": session.title,
            "goal": session.goal,
            "status": session.status,
            "leader_agent_id": session.leader_agent_id,
        },
        "roadmap": [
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
        "agents": [agent.model_dump() for agent in agents],
        "pending_questions": [
            q.model_dump() for q in pending_questions
        ],
    }


async def _save_skill(args: dict[str, Any], ctx: ToolContext) -> str:
    name = str(args.get("name") or "").strip()
    if not name:
        return "Error: name is required"
    from skills import registry as skill_registry

    scripts = args.get("scripts") if isinstance(args.get("scripts"), dict) else {}
    resources = args.get("resources") if isinstance(args.get("resources"), dict) else {}
    payload = {
        "description": str(args.get("description") or "").strip(),
        "when_to_use": str(args.get("when_to_use") or "").strip(),
        "body": str(args.get("body") or "").strip(),
    }
    try:
        skill_registry.get_skill(name)
        exists = True
    except (FileNotFoundError, ValueError):
        exists = False
    try:
        if exists:
            detail = skill_registry.update_skill(name, payload)
            applied = "update"
        else:
            detail = skill_registry.create_skill(
                {
                    "name": name,
                    **payload,
                    "scripts": {str(k): str(v) for k, v in scripts.items()},
                    "resources": {str(k): str(v) for k, v in resources.items()},
                }
            )
            applied = "create"
    except (ValueError, OSError) as exc:
        return f"Error: {exc}"
    session_store.append_session_transcript(
        ctx.session_id,
        {
            "type": "skill_saved",
            "content": f"{applied} skill {detail.name}",
            "skill_name": detail.name,
            "agent_id": ctx.agent_id,
            "timestamp": utc_now(),
        },
    )
    return _json({"ok": True, "applied": applied, "name": detail.name})


async def _delete_skill(args: dict[str, Any], ctx: ToolContext) -> str:
    name = str(args.get("name") or "").strip()
    if not name:
        return "Error: name is required"
    from skills import registry as skill_registry

    try:
        skill_registry.delete_skill(name)
    except (FileNotFoundError, ValueError) as exc:
        return f"Error: {exc}"
    session_store.append_session_transcript(
        ctx.session_id,
        {
            "type": "skill_deleted",
            "content": name,
            "skill_name": name,
            "agent_id": ctx.agent_id,
            "timestamp": utc_now(),
        },
    )
    return _json({"ok": True, "deleted": name})


async def _run_reflection(args: dict[str, Any], ctx: ToolContext) -> str:
    from memory import reflection

    leader = session_store.get_leader_meta(ctx.session_id)
    model_id = args.get("model_id") or (leader.model_id if leader else None)
    result = await reflection.run_reflection(ctx.session_id, model_id)
    summary = {
        k: result.get(k)
        for k in (
            "status",
            "action",
            "applied",
            "expertise_id",
            "skill_action",
            "skill_name",
            "error",
        )
        if k in result
    }
    return _json({"ok": result.get("status") == "ok", **summary})


def _pause_for_human(ctx: ToolContext) -> None:
    for meta in session_store.list_agents(ctx.session_id):
        if meta.id == ctx.agent_id:
            continue
        if meta.status in ("working", "waiting_input"):
            session_store.set_agent_status(ctx.session_id, meta.id, "paused")
    session_store.set_session_status(ctx.session_id, "waiting_human")
    session_store.set_agent_status(ctx.session_id, ctx.agent_id, "waiting_human")


def _create_and_wait_question(
    ctx: ToolContext,
    *,
    question: str,
    options: list[str],
    kind: str = "human_question",
    meta: dict[str, Any] | None = None,
    context: str = "",
):
    item = questions.create_question(
        ctx.session_id,
        question=question,
        leader_id=ctx.agent_id,
        context=context,
        options=options,
        blocking=True,
        kind=kind,
        meta=meta,
    )
    session_store.append_session_transcript(
        ctx.session_id,
        {
            "type": "question_asked",
            "content": question,
            "question_id": item.id,
            "agent_id": ctx.agent_id,
            "blocking": True,
            "kind": kind,
            "timestamp": utc_now(),
        },
    )
    _pause_for_human(ctx)
    return item


async def _request_host_mount_access(args: dict[str, Any], ctx: ToolContext) -> str:
    question = str(args.get("question") or "").strip()
    if not question:
        return "Error: question is required"
    mode = str(args.get("mode") or "ro").strip().lower()
    if mode not in ("ro", "rw"):
        return "Error: mode must be 'ro' or 'rw'"
    reason = str(args.get("reason") or "").strip()
    item = _create_and_wait_question(
        ctx,
        question=question,
        options=["允许只读挂载", "允许读写挂载", "拒绝"],
        kind="host_mount_request",
        meta={"requested_mode": mode, "reason": reason},
        context=reason,
    )
    return _json(
        {
            "ok": True,
            "question_id": item.id,
            "requested_mode": mode,
            "status": "pending",
            "note": (
                "Question shown to the human. End your turn with a short status; "
                "you will be resumed with the decision. If granted ro only, do not "
                "retry a rw mount."
            ),
        }
    )


async def _get_session_state(args: dict[str, Any], ctx: ToolContext) -> str:
    return _json(_state_payload(ctx.session_id))


async def _propose_roadmap(args: dict[str, Any], ctx: ToolContext) -> str:
    raw_nodes = args.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        return "Error: nodes must be a non-empty list"
    existing = session_store.get_roadmap(ctx.session_id)
    if existing.nodes:
        return "Error: roadmap already exists; use revise_roadmap to change it"
    nodes: list[RoadmapNode] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("id") or f"step-{index + 1}").strip()
        if not node_id or node_id in seen_ids:
            node_id = f"step-{index + 1}"
        while node_id in seen_ids:
            node_id = f"{node_id}-x"
        seen_ids.add(node_id)
        title = str(item.get("title") or f"Step {index + 1}").strip()
        description = str(item.get("description") or "").strip()
        deps_raw = item.get("depends_on") or []
        deps = [str(d) for d in deps_raw] if isinstance(deps_raw, list) else []
        nodes.append(
            RoadmapNode(
                id=node_id,
                title=title,
                description=description,
                status="pending",
                depends_on=deps,
            )
        )
    if not nodes:
        return "Error: no valid roadmap nodes"
    valid_ids = {node.id for node in nodes}
    for node in nodes:
        node.depends_on = [
            dep for dep in node.depends_on if dep in valid_ids and dep != node.id
        ]
    roadmap = Roadmap(nodes=nodes)
    session_store.save_roadmap(
        ctx.session_id,
        roadmap,
        reason=str(args.get("reason") or "initial roadmap"),
        actor_id=ctx.agent_id,
        operations=[{"op": "propose"}],
    )
    return _json({"ok": True, "nodes": [n.model_dump() for n in nodes]})


async def _revise_roadmap(args: dict[str, Any], ctx: ToolContext) -> str:
    reason = str(args.get("reason") or "").strip()
    raw_ops = args.get("operations")
    if not isinstance(raw_ops, list) or not raw_ops:
        return "Error: operations must be a non-empty list"
    roadmap = session_store.get_roadmap(ctx.session_id)
    nodes = list(roadmap.nodes)
    by_id = {node.id: node for node in nodes}
    applied: list[dict[str, Any]] = []

    for raw in raw_ops:
        if not isinstance(raw, dict):
            return "Error: each operation must be an object"
        op = str(raw.get("op") or raw.get("type") or "").strip()
        if op == "add":
            node_id = str(raw.get("id") or raw.get("node_id") or "").strip()
            if not node_id or node_id in by_id:
                node_id = f"node-{uuid.uuid4().hex[:6]}"
            title = str(raw.get("title") or "").strip()
            if not title:
                return "Error: add operation requires title"
            deps = raw.get("depends_on") or []
            deps = [str(d) for d in deps] if isinstance(deps, list) else []
            node = RoadmapNode(
                id=node_id,
                title=title,
                description=str(raw.get("description") or "").strip(),
                status=raw.get("status") if raw.get("status") in ("pending", "working", "failed", "done") else "pending",
                depends_on=[d for d in deps if d in by_id],
            )
            nodes.append(node)
            by_id[node.id] = node
            applied.append({"op": "add", "id": node.id, "title": node.title})
        elif op == "update":
            node_id = str(raw.get("node_id") or raw.get("id") or "").strip()
            node = by_id.get(node_id)
            if not node:
                return f"Error: node not found: {node_id}"
            if "title" in raw and str(raw["title"]).strip():
                node.title = str(raw["title"]).strip()
            if "description" in raw:
                node.description = str(raw["description"] or "").strip()
            if "status" in raw:
                status = str(raw["status"])
                if status not in ("pending", "working", "failed", "done"):
                    return f"Error: invalid node status: {status}"
                node.status = status  # type: ignore[assignment]
            if "depends_on" in raw:
                deps = raw["depends_on"] or []
                if isinstance(deps, list):
                    node.depends_on = [
                        str(d) for d in deps if str(d) in by_id and str(d) != node.id
                    ]
            applied.append({"op": "update", "id": node.id, "status": node.status})
        elif op == "cancel":
            node_id = str(raw.get("node_id") or raw.get("id") or "").strip()
            node = by_id.pop(node_id, None)
            if not node:
                return f"Error: node not found: {node_id}"
            nodes = [n for n in nodes if n.id != node_id]
            for other in nodes:
                other.depends_on = [d for d in other.depends_on if d != node_id]
            applied.append({"op": "cancel", "id": node_id})
        elif op == "replace":
            node_id = str(raw.get("node_id") or raw.get("id") or "").strip()
            old = by_id.get(node_id)
            if not old:
                return f"Error: node not found: {node_id}"
            new_id = str(raw.get("new_id") or f"{node_id}-alt").strip()
            while new_id in by_id:
                new_id = f"{new_id}-x"
            new_node = RoadmapNode(
                id=new_id,
                title=str(raw.get("title") or old.title).strip(),
                description=str(raw.get("description") or old.description).strip(),
                status="pending",
                depends_on=list(raw.get("depends_on") or old.depends_on),
            )
            old.status = "failed"
            nodes.append(new_node)
            by_id[new_node.id] = new_node
            applied.append(
                {"op": "replace", "old_id": old.id, "new_id": new_node.id}
            )
        else:
            return f"Error: unknown roadmap operation: {op}"

    valid_ids = {node.id for node in nodes}
    for node in nodes:
        node.depends_on = [
            dep for dep in node.depends_on if dep in valid_ids and dep != node.id
        ]
    session_store.save_roadmap(
        ctx.session_id,
        Roadmap(nodes=nodes),
        reason=reason or "roadmap revision",
        actor_id=ctx.agent_id,
        operations=applied,
    )
    return _json(
        {
            "ok": True,
            "reason": reason,
            "applied": applied,
            "nodes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "status": n.status,
                    "depends_on": n.depends_on,
                }
                for n in nodes
            ],
        }
    )


async def _spawn_subagent(args: dict[str, Any], ctx: ToolContext) -> str:
    task = str(args.get("task") or "").strip()
    if not task:
        return "Error: task is required"
    raw_max_rounds = args.get("max_rounds")
    if raw_max_rounds is None:
        return (
            "Error: max_rounds is required for a new sub-agent. You must explicitly "
            "specify it (use 25 if the default is appropriate)."
        )
    try:
        max_rounds = int(raw_max_rounds)
    except (TypeError, ValueError):
        return "Error: max_rounds must be a positive integer"
    if max_rounds < 1:
        return "Error: max_rounds must be >= 1"
    node_id_raw = args.get("node_id")
    node_id = str(node_id_raw).strip() if node_id_raw else None

    expertise_id_raw = args.get("expertise_id") or args.get("expert_name")
    expertise_id = str(expertise_id_raw).strip() if expertise_id_raw else None
    expert_name_raw = args.get("expert_name") or expertise_id
    expert_name = str(expert_name_raw).strip() if expert_name_raw else None
    if expertise_id:
        try:
            validate_expertise_name(expertise_id)
        except ValueError as exc:
            return f"Error: {exc}"

    model_id = args.get("model_id")
    model_id = str(model_id).strip() if model_id else None

    mounts_raw = args.get("mounts") or []
    mounts: list[Mount] = []
    if isinstance(mounts_raw, list):
        for item in mounts_raw:
            if isinstance(item, dict):
                try:
                    mounts.append(Mount.model_validate(item))
                except ValueError as exc:
                    return f"Error: invalid mount: {exc}"
    resources = None
    if isinstance(args.get("resources"), dict):
        try:
            resources = ResourceSpec.model_validate(args["resources"])
        except ValueError as exc:
            return f"Error: invalid resources: {exc}"
    whole_mounts = [m for m in mounts if is_whole_host_mount(m.host)]
    if whole_mounts:
        required_mode = "rw" if any(m.mode == "rw" for m in whole_mounts) else "ro"
        grant = session_store.get_host_mount_grant(ctx.session_id)
        grant_mode = str(grant.get("mode")) if grant and grant.get("mode") else None
        covered = grant_mode == "rw" or (
            grant_mode == "ro" and required_mode == "ro"
        )
        if not covered:
            reason = str(args.get("mount_reason") or "").strip()
            hosts = ", ".join(
                sorted(
                    {
                        str(Path(m.host).expanduser().resolve())
                        for m in whole_mounts
                        if m.host
                    }
                )
            )
            mode_label = "读写 (rw)" if required_mode == "rw" else "只读 (ro)"
            question_text = (
                "是否允许子代理挂载整台电脑/系统目录？\n"
                f"路径：{hosts}\n请求权限：{mode_label}"
                + (f"\n原因：{reason}" if reason else "")
                + "\n请选择允许只读、允许读写或拒绝。"
            )
            item = _create_and_wait_question(
                ctx,
                question=question_text,
                options=["允许只读挂载", "允许读写挂载", "拒绝"],
                kind="host_mount_request",
                meta={
                    "requested_mode": required_mode,
                    "hosts": hosts,
                    "reason": reason,
                    "leader_id": ctx.agent_id,
                    "mounts": [m.model_dump() for m in whole_mounts],
                    "source": "spawn_subagent",
                },
                context=reason,
            )
            return _json(
                {
                    "ok": False,
                    "requires_human_approval": True,
                    "question_id": item.id,
                    "requested_mode": required_mode,
                    "note": (
                        "Whole-computer mount requires human approval before spawn. "
                        "Question created; end your turn and wait for the answer."
                    ),
                }
            )

    override = EnvironmentOverride(
        image=str(args.get("image")).strip() if args.get("image") else None,
        container_name=(
            str(args.get("container_name")).strip()
            if args.get("container_name")
            else None
        ),
        packages=[str(p) for p in (args.get("packages") or []) if str(p).strip()],
        mounts=mounts,
        resources=resources,
    )

    session_dir = session_store.session_dir(ctx.session_id)
    workspace = session_dir / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    agent_id = str(uuid.uuid4())
    expertise_env = load_expertise_environment(expertise_id)
    try:
        spec = merge_runtime_spec(
            agent_id=agent_id,
            session_id=ctx.session_id,
            workspace_host=str(workspace),
            expertise=expertise_env,
            override=override,
        )
    except ValueError as exc:
        return f"Error: invalid environment: {exc}"

    meta = session_store.create_agent(
        ctx.session_id,
        agent_id=agent_id,
        expert_name=expert_name,
        role="expert" if (expert_name or expertise_id) else "subagent",
        status="idle",
        parent_agent_id=ctx.agent_id,
        node_id=node_id,
        max_rounds=max_rounds,
        expertise_id=expertise_id,
        model_id=model_id,
        environment=spec.model_dump(),
    )
    if node_id:
        roadmap = session_store.get_roadmap(ctx.session_id)
        changed = False
        for node in roadmap.nodes:
            if node.id == node_id:
                if agent_id not in node.agent_ids:
                    node.agent_ids.append(agent_id)
                if node.status == "pending":
                    node.status = "working"
                changed = True
                break
        if changed:
            session_store.save_roadmap(
                ctx.session_id,
                roadmap,
                reason=f"attached subagent to {node_id}",
                actor_id=ctx.agent_id,
                operations=[
                    {
                        "op": "link_agent",
                        "node_id": node_id,
                        "agent_id": agent_id,
                    }
                ],
            )

    if whole_mounts:
        mount_desc = ", ".join(
            f"{m.host}->{m.container}({m.mode})" for m in whole_mounts
        )
        grant = session_store.get_host_mount_grant(ctx.session_id) or {}
        session_store.append_session_transcript(
            ctx.session_id,
            {
                "type": "host_mount_used",
                "content": mount_desc,
                "agent_id": meta.id,
                "mounts": [m.model_dump() for m in whole_mounts],
                "grant_mode": grant.get("mode"),
                "timestamp": utc_now(),
            },
        )
        session_store.append_agent_transcript(
            ctx.session_id,
            ctx.agent_id,
            {
                "type": "warning",
                "content": (
                    f"已使用用户授权的整机挂载：{mount_desc} "
                    f"(授权模式: {grant.get('mode', 'unknown')})"
                ),
                "timestamp": utc_now(),
            },
        )

    from sessions.models import AgentSummary  # noqa: F401
    from sub_agent.definition.naming import agent_display_name
    from sub_agent.runtime import runner

    runner.submit_user_message(
        ctx.session_id, agent_id, task, model_id=model_id
    )
    return _json(
        {
            "ok": True,
            "agent_id": meta.id,
            "display_name": agent_display_name(meta.expert_name, meta.id),
            "node_id": node_id,
            "role": meta.role,
            "container_name": spec.container_name,
            "image": spec.image,
            "max_rounds": max_rounds,
            "host_mount_mode": (
                (session_store.get_host_mount_grant(ctx.session_id) or {}).get("mode")
                if whole_mounts
                else None
            ),
            "note": "Sub-agent started in the background. Use wait_for_events to receive its completion or question.",
        }
    )


async def _send_message(args: dict[str, Any], ctx: ToolContext) -> str:
    agent_id = str(args.get("agent_id") or "").strip()
    message = str(args.get("message") or "").strip()
    if not agent_id or not message:
        return "Error: agent_id and message are required"
    if agent_id == ctx.agent_id:
        return "Error: cannot send a message to yourself"
    try:
        session_store.get_agent_meta(ctx.session_id, agent_id)
    except FileNotFoundError:
        return f"Error: agent not found: {agent_id}"
    from sub_agent.runtime import runner

    runner.submit_user_message(ctx.session_id, agent_id, message)
    return _json(
        {
            "ok": True,
            "agent_id": agent_id,
            "delivered": True,
            "running": runner.is_running(ctx.session_id, agent_id),
        }
    )


async def _restart_subagent(args: dict[str, Any], ctx: ToolContext) -> str:
    agent_id = str(args.get("agent_id") or "").strip()
    if not agent_id:
        return "Error: agent_id is required"
    if agent_id == ctx.agent_id:
        return "Error: cannot restart the Task Leader itself"
    raw_max_rounds = args.get("max_rounds")
    if raw_max_rounds is None:
        return "Error: max_rounds is required when restarting a sub-agent"
    try:
        max_rounds = int(raw_max_rounds)
    except (TypeError, ValueError):
        return "Error: max_rounds must be a positive integer"
    if max_rounds < 1:
        return "Error: max_rounds must be >= 1"
    try:
        meta = session_store.get_agent_meta(ctx.session_id, agent_id)
    except FileNotFoundError:
        return f"Error: agent not found: {agent_id}"
    if meta.role == "leader":
        return "Error: cannot restart the Task Leader"
    from sub_agent.runtime import runner

    if runner.is_running(ctx.session_id, agent_id):
        return (
            "Error: agent is still running. Use send_message for guidance or "
            "pause/cancel it before restarting."
        )
    model_id = args.get("model_id")
    model_id = str(model_id).strip() if model_id else None
    meta.max_rounds = max_rounds
    if model_id:
        meta.model_id = model_id
    meta.updated_at = utc_now()
    session_store.save_agent_meta(meta)

    message = str(args.get("message") or "").strip()
    if not message:
        message = (
            f"Your previous run ended. Resume working on your assigned task with "
            f"the new max_rounds limit of {max_rounds}."
        )

    if meta.node_id:
        roadmap = session_store.get_roadmap(ctx.session_id)
        changed = False
        for node in roadmap.nodes:
            if node.id == meta.node_id and node.status not in ("working",):
                node.status = "working"
                changed = True
                break
        if changed:
            session_store.save_roadmap(
                ctx.session_id,
                roadmap,
                reason=f"restart subagent for {meta.node_id}",
                actor_id=ctx.agent_id,
                operations=[
                    {
                        "op": "restart_agent",
                        "node_id": meta.node_id,
                        "agent_id": agent_id,
                        "max_rounds": max_rounds,
                    }
                ],
            )

    runner.submit_user_message(
        ctx.session_id, agent_id, message, model_id=model_id or meta.model_id
    )
    session_store.append_session_transcript(
        ctx.session_id,
        {
            "type": "agent_restarted",
            "content": f"max_rounds={max_rounds}",
            "agent_id": agent_id,
            "max_rounds": max_rounds,
            "timestamp": utc_now(),
        },
    )
    return _json(
        {
            "ok": True,
            "agent_id": agent_id,
            "max_rounds": max_rounds,
            "status": "restarted",
            "note": "Sub-agent restarted with its existing session context.",
        }
    )


async def _ask_human(args: dict[str, Any], ctx: ToolContext) -> str:
    question = str(args.get("question") or "").strip()
    if not question:
        return "Error: question is required"
    options_raw = args.get("options") or []
    options = (
        [str(item) for item in options_raw if str(item).strip()]
        if isinstance(options_raw, list)
        else []
    )
    blocking = bool(args.get("blocking", True))
    context = str(args.get("context") or "").strip()
    if blocking:
        question_item = _create_and_wait_question(
            ctx,
            question=question,
            options=options,
            context=context,
        )
    else:
        question_item = questions.create_question(
            ctx.session_id,
            question=question,
            leader_id=ctx.agent_id,
            context=context,
            options=options,
            blocking=False,
        )
        session_store.append_session_transcript(
            ctx.session_id,
            {
                "type": "question_asked",
                "content": question,
                "question_id": question_item.id,
                "agent_id": ctx.agent_id,
                "blocking": False,
                "timestamp": utc_now(),
            },
        )
    return _json(
        {
            "ok": True,
            "question_id": question_item.id,
            "status": "pending",
            "blocking": blocking,
            "note": (
                "Question is now shown to the human. End your turn with a short "
                "status; you will be resumed with the answer."
                if blocking
                else "Question recorded; continue working. The answer will arrive later."
            ),
        }
    )


async def _wait_for_events(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        timeout = float(args.get("timeout_seconds") or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    timeout = max(1.0, min(timeout, 120.0))
    deadline = time.monotonic() + timeout
    while True:
        events = mailbox.read_unread(ctx.session_id, ctx.agent_id, advance=True)
        if events:
            return _json({"events": events})
        try:
            owner = session_store.get_agent_meta(ctx.session_id, ctx.agent_id)
            if owner.status in ("paused", "waiting_human"):
                return _json(
                    {
                        "events": [],
                        "note": f"leader status is {owner.status}",
                    }
                )
        except FileNotFoundError:
            pass
        if time.monotonic() >= deadline:
            state = _state_payload(ctx.session_id)
            return _json(
                {
                    "events": [],
                    "timeout": True,
                    "agents": state["agents"],
                    "roadmap": state["roadmap"],
                }
            )
        await asyncio.sleep(0.5)


def build_leader_registry() -> ToolRegistry:
    base = build_default_registry()
    registry = ToolRegistry()
    for name in ("list_files", "read_file", "web_fetch", "load_skill"):
        tool = base.get(name)
        if tool is not None:
            registry.register(tool)

    registry.register(
        Tool(
            name="get_session_state",
            description="Return current roadmap, agents/statuses and pending human questions.",
            parameters={"type": "object", "properties": {}},
            handler=_get_session_state,
        )
    )
    registry.register(
        Tool(
            name="propose_roadmap",
            description="Create the initial task roadmap. Nodes have short title, brief description and depends_on ids.",
            parameters={
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "nodes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "title": {"type": "string"},
                                "description": {"type": "string"},
                                "depends_on": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                            },
                            "required": ["title"],
                        },
                    },
                },
                "required": ["nodes"],
            },
            handler=_propose_roadmap,
        )
    )
    registry.register(
        Tool(
            name="revise_roadmap",
            description="Apply structured changes to the roadmap (add, update, cancel, replace) with a reason.",
            parameters={
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "operations": {
                        "type": "array",
                        "items": {"type": "object"},
                    },
                },
                "required": ["reason", "operations"],
            },
            handler=_revise_roadmap,
        )
    )
    registry.register(
        Tool(
            name="spawn_subagent",
            description="Create and start a sub-agent for a roadmap node. Provide a self-contained task brief.",
            parameters={
                "type": "object",
                "properties": {
                    "node_id": {"type": "string"},
                    "task": {"type": "string"},
                    "max_rounds": {"type": "integer", "minimum": 1},
                    "expert_name": {"type": "string"},
                    "expertise_id": {"type": "string"},
                    "model_id": {"type": "string"},
                    "image": {"type": "string"},
                    "packages": {"type": "array", "items": {"type": "string"}},
                    "container_name": {"type": "string"},
                    "resources": {
                        "type": "object",
                        "properties": {
                            "memory_mb": {"type": "integer"},
                            "cpus": {"type": "number"},
                            "pids_limit": {"type": "integer"},
                        },
                    },
                    "mounts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "host": {"type": "string"},
                                "container": {"type": "string"},
                                "mode": {"enum": ["ro", "rw"]},
                            },
                            "required": ["host", "container"],
                        },
                    },
                    "mount_reason": {
                        "type": "string",
                        "description": "Why a whole-host mount is needed (shown in the human approval question).",
                    },
                },
                "required": ["task", "max_rounds"],
            },
            handler=_spawn_subagent,
        )
    )
    registry.register(
        Tool(
            name="restart_subagent",
            description=(
                "Restart an exited sub-agent with its existing session context and "
                "a new explicit max_rounds limit. Optionally send a new message/model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "max_rounds": {"type": "integer", "minimum": 1},
                    "message": {"type": "string"},
                    "model_id": {"type": "string"},
                },
                "required": ["agent_id", "max_rounds"],
            },
            handler=_restart_subagent,
        )
    )
    registry.register(
        Tool(
            name="send_message",
            description="Send guidance/interjection to a sub-agent (delivered on its next loop step; also resumes waiting agents).",
            parameters={
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["agent_id", "message"],
            },
            handler=_send_message,
        )
    )
    registry.register(
        Tool(
            name="save_skill",
            description=(
                "Create or update a reusable skill package (lowercase slug name, "
                "description, when_to_use, Markdown body, optional scripts/resources)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "when_to_use": {"type": "string"},
                    "body": {"type": "string"},
                    "scripts": {"type": "object"},
                    "resources": {"type": "object"},
                },
                "required": ["name"],
            },
            handler=_save_skill,
        )
    )
    registry.register(
        Tool(
            name="delete_skill",
            description="Delete a skill package by name.",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
            handler=_delete_skill,
        )
    )
    registry.register(
        Tool(
            name="run_reflection",
            description=(
                "Trigger a Reflection pass for this session to create/update "
                "expertise and skills based on the work done so far."
            ),
            parameters={
                "type": "object",
                "properties": {"model_id": {"type": "string"}},
            },
            handler=_run_reflection,
        )
    )
    registry.register(
        Tool(
            name="request_host_mount_access",
            description=(
                "Ask the human to approve a whole-computer/system-root host mount "
                "for sub-agents. Default mode is ro; rw requires explicit approval. "
                "Write the question in the user's language."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "mode": {"enum": ["ro", "rw"]},
                    "reason": {"type": "string"},
                },
                "required": ["question"],
            },
            handler=_request_host_mount_access,
        )
    )
    registry.register(
        Tool(
            name="ask_human",
            description="Ask the human a decision question. blocking=true pauses new dispatch and child agents.",
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "context": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "blocking": {"type": "boolean"},
                },
                "required": ["question"],
            },
            handler=_ask_human,
        )
    )
    registry.register(
        Tool(
            name="wait_for_events",
            description="Wait for sub-agent completion or question events in the leader inbox. Returns after timeout with current state.",
            parameters={
                "type": "object",
                "properties": {
                    "timeout_seconds": {"type": "number", "minimum": 1, "maximum": 120}
                },
            },
            handler=_wait_for_events,
        )
    )
    return registry
