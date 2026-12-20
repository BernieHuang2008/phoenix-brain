from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import data_dir, ensure_data_layout
from realtime import notify
from sessions.models import (
    AgentDetailResponse,
    AgentMeta,
    AgentSummary,
    Roadmap,
    RoadmapNode,
    RoadmapNodeView,
    RoadmapView,
    SessionDetail,
    SessionMeta,
    TranscriptEntry,
    utc_now,
)
from sub_agent.definition.naming import agent_display_name


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            entries.append(json.loads(line))
    return entries


def _sessions_root() -> Path:
    ensure_data_layout()
    return data_dir() / "sessions"


def session_dir(session_id: str) -> Path:
    return _sessions_root() / session_id


def agent_dir(session_id: str, agent_id: str) -> Path:
    return session_dir(session_id) / "subagents" / agent_id


def _require_session_dir(session_id: str) -> Path:
    path = session_dir(session_id)
    if not (path / "meta.json").exists():
        raise FileNotFoundError(f"session not found: {session_id}")
    return path


def _summary_from_meta(meta: AgentMeta) -> AgentSummary:
    return AgentSummary(
        id=meta.id,
        display_name=agent_display_name(meta.expert_name, meta.id),
        status=meta.status,
        expert_name=meta.expert_name,
        role=meta.role,
        node_id=meta.node_id,
        max_rounds=meta.max_rounds,
    )


def create_session(
    *,
    title: str,
    goal: str = "",
    project: str | None = None,
    tags: list[str] | None = None,
    roadmap: Roadmap | None = None,
    created_at: str | None = None,
    leader_agent_id: str | None = None,
) -> SessionMeta:
    now = created_at or utc_now()
    session_id = str(uuid.uuid4())
    meta = SessionMeta(
        id=session_id,
        title=title,
        goal=goal,
        created_at=now,
        updated_at=now,
        project=project,
        tags=tags or [],
        leader_agent_id=leader_agent_id,
    )
    path = session_dir(session_id)
    for sub in ("workspace", "artifacts", "subagents"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    _atomic_write_json(path / "meta.json", meta.model_dump())
    _atomic_write_json(path / "roadmap.json", (roadmap or Roadmap()).model_dump())
    (path / "transcript.jsonl").touch()
    notify("session_changed", session_id=session_id)
    return meta


def list_sessions() -> list[SessionMeta]:
    root = _sessions_root()
    sessions: list[SessionMeta] = []
    for child in root.iterdir():
        meta_file = child / "meta.json"
        if child.is_dir() and meta_file.exists():
            try:
                sessions.append(SessionMeta.model_validate(_read_json(meta_file)))
            except (ValueError, OSError):
                continue
    sessions.sort(key=lambda item: item.created_at, reverse=True)
    return sessions


def get_session(session_id: str) -> SessionMeta:
    path = _require_session_dir(session_id)
    return SessionMeta.model_validate(_read_json(path / "meta.json"))


def save_session_meta(meta: SessionMeta) -> None:
    path = session_dir(meta.id)
    meta.updated_at = utc_now()
    _atomic_write_json(path / "meta.json", meta.model_dump())
    notify("session_changed", session_id=meta.id)


def update_session(
    session_id: str,
    *,
    title: str | None = None,
    goal: str | None = None,
) -> SessionMeta:
    meta = get_session(session_id)
    if title is not None:
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("title must not be empty")
        meta.title = cleaned
    if goal is not None:
        meta.goal = goal.strip()
    save_session_meta(meta)
    return meta


def get_roadmap(session_id: str) -> Roadmap:
    path = _require_session_dir(session_id)
    roadmap_file = path / "roadmap.json"
    if not roadmap_file.exists():
        return Roadmap()
    return Roadmap.model_validate(_read_json(roadmap_file))


def save_roadmap(
    session_id: str,
    roadmap: Roadmap,
    *,
    reason: str = "",
    actor_id: str | None = None,
    operations: list[dict[str, Any]] | None = None,
) -> Roadmap:
    path = _require_session_dir(session_id)
    _atomic_write_json(path / "roadmap.json", roadmap.model_dump())
    history_file = path / "roadmap_history.jsonl"
    try:
        version = len(_read_jsonl(history_file)) + 1
    except OSError:
        version = 1
    _append_jsonl(
        history_file,
        {
            "version": version,
            "timestamp": utc_now(),
            "actor_id": actor_id,
            "reason": reason,
            "operations": operations or [],
            "nodes": [node.model_dump() for node in roadmap.nodes],
        },
    )
    notify("session_changed", session_id=session_id)
    return roadmap


def get_roadmap_history(session_id: str) -> list[dict[str, Any]]:
    path = _require_session_dir(session_id)
    return _read_jsonl(path / "roadmap_history.jsonl")


def set_session_status(session_id: str, status: str) -> SessionMeta:
    meta = get_session(session_id)
    meta.status = status
    save_session_meta(meta)
    return meta


def set_session_leader(session_id: str, leader_agent_id: str) -> SessionMeta:
    meta = get_session(session_id)
    meta.leader_agent_id = leader_agent_id
    save_session_meta(meta)
    return meta


def get_leader_meta(session_id: str) -> AgentMeta | None:
    session = get_session(session_id)
    if session.leader_agent_id:
        try:
            return get_agent_meta(session_id, session.leader_agent_id)
        except FileNotFoundError:
            pass
    for meta in list_agents(session_id):
        if meta.role == "leader":
            return meta
    return None


def create_agent(
    session_id: str,
    *,
    expert_name: str | None = None,
    role: str = "subagent",
    status: str = "idle",
    agent_id: str | None = None,
    parent_agent_id: str | None = None,
    node_id: str | None = None,
    max_rounds: int | None = None,
    expertise_id: str | None = None,
    model_id: str | None = None,
    environment: dict[str, Any] | None = None,
    created_at: str | None = None,
) -> AgentMeta:
    _require_session_dir(session_id)
    now = created_at or utc_now()
    aid = agent_id or str(uuid.uuid4())
    meta = AgentMeta(
        id=aid,
        session_id=session_id,
        expert_name=expert_name,
        role=role,
        status=status,  # type: ignore[arg-type]
        created_at=now,
        updated_at=now,
        parent_agent_id=parent_agent_id,
        node_id=node_id,
        max_rounds=max_rounds,
        expertise_id=expertise_id,
        model_id=model_id,
        environment=environment,
    )
    path = agent_dir(session_id, aid)
    for sub in ("artifacts",):
        (path / sub).mkdir(parents=True, exist_ok=True)
    _atomic_write_json(path / "meta.json", meta.model_dump())
    (path / "transcript.jsonl").touch()
    _append_jsonl(
        session_dir(session_id) / "transcript.jsonl",
        {
            "type": "agent_created",
            "content": agent_display_name(expert_name, aid),
            "agent_id": aid,
            "timestamp": now,
        },
    )
    notify("session_changed", session_id=session_id)
    return meta


def save_agent_meta(meta: AgentMeta) -> AgentMeta:
    path = agent_dir(meta.session_id, meta.id) / "meta.json"
    if not path.exists():
        raise FileNotFoundError(f"agent not found: {meta.id}")
    _atomic_write_json(path, meta.model_dump())
    notify("session_changed", session_id=meta.session_id, agent_id=meta.id)
    return meta


def get_agent_meta(session_id: str, agent_id: str) -> AgentMeta:
    path = agent_dir(session_id, agent_id) / "meta.json"
    if not path.exists():
        raise FileNotFoundError(f"agent not found: {agent_id}")
    return AgentMeta.model_validate(_read_json(path))


def list_agents(session_id: str) -> list[AgentMeta]:
    _require_session_dir(session_id)
    root = session_dir(session_id) / "subagents"
    agents: list[AgentMeta] = []
    if not root.exists():
        return agents
    for child in sorted(root.iterdir()):
        meta_file = child / "meta.json"
        if child.is_dir() and meta_file.exists():
            try:
                agents.append(AgentMeta.model_validate(_read_json(meta_file)))
            except (ValueError, OSError):
                continue
    return agents


def list_agent_summaries(session_id: str) -> list[AgentSummary]:
    return [_summary_from_meta(meta) for meta in list_agents(session_id)]


def get_session_detail(session_id: str) -> SessionDetail:
    session = get_session(session_id)
    agents = list_agent_summaries(session_id)
    by_id = {agent.id: agent for agent in agents}
    roadmap = get_roadmap(session_id)
    node_views = [
        RoadmapNodeView(
            **node.model_dump(),
            agents=[by_id[aid] for aid in node.agent_ids if aid in by_id],
        )
        for node in roadmap.nodes
    ]
    return SessionDetail(
        session=session,
        roadmap=RoadmapView(nodes=node_views),
        agents=agents,
    )


def append_agent_transcript(
    session_id: str, agent_id: str, entry: dict[str, Any]
) -> TranscriptEntry:
    get_agent_meta(session_id, agent_id)
    payload = TranscriptEntry.model_validate(entry)
    entry_dict = payload.model_dump()
    _append_jsonl(agent_dir(session_id, agent_id) / "transcript.jsonl", entry_dict)
    notify(
        "agent_entry",
        session_id=session_id,
        agent_id=agent_id,
        entry=entry_dict,
        entry_type=payload.type,
    )
    return payload


def append_session_transcript(
    session_id: str, entry: dict[str, Any]
) -> TranscriptEntry:
    _require_session_dir(session_id)
    payload = TranscriptEntry.model_validate(entry)
    payload_dict = payload.model_dump()
    payload_dict.update(payload.model_extra or {})
    _append_jsonl(session_dir(session_id) / "transcript.jsonl", payload_dict)
    notify("session_changed", session_id=session_id, entry_type=payload.type)
    return payload


def read_agent_transcript(session_id: str, agent_id: str) -> list[TranscriptEntry]:
    get_agent_meta(session_id, agent_id)
    return [
        TranscriptEntry.model_validate(item)
        for item in _read_jsonl(agent_dir(session_id, agent_id) / "transcript.jsonl")
    ]


def get_agent_detail(session_id: str, agent_id: str) -> AgentDetailResponse:
    meta = get_agent_meta(session_id, agent_id)
    return AgentDetailResponse(
        agent=_summary_from_meta(meta),
        meta=meta,
        transcript=read_agent_transcript(session_id, agent_id),
    )


def set_agent_status(session_id: str, agent_id: str, status: str) -> AgentSummary:
    meta = get_agent_meta(session_id, agent_id)
    meta.status = status  # type: ignore[assignment]
    meta.updated_at = utc_now()
    _atomic_write_json(agent_dir(session_id, agent_id) / "meta.json", meta.model_dump())
    _append_jsonl(
        session_dir(session_id) / "transcript.jsonl",
        {
            "type": "agent_status",
            "content": status,
            "agent_id": agent_id,
            "timestamp": meta.updated_at,
        },
    )
    notify(
        "agent_changed",
        session_id=session_id,
        agent_id=agent_id,
        status=status,
    )
    return _summary_from_meta(meta)


def pause_agent(session_id: str, agent_id: str) -> AgentSummary:
    meta = get_agent_meta(session_id, agent_id)
    if meta.status in ("done", "failed", "cancelled", "max_rounds"):
        return _summary_from_meta(meta)
    return set_agent_status(session_id, agent_id, "paused")


def resume_agent(session_id: str, agent_id: str) -> AgentSummary:
    meta = get_agent_meta(session_id, agent_id)
    if meta.status != "paused":
        return _summary_from_meta(meta)
    return set_agent_status(session_id, agent_id, "working")


def send_message_to_agent(session_id: str, agent_id: str, content: str) -> TranscriptEntry:
    now = utc_now()
    entry = append_agent_transcript(
        session_id,
        agent_id,
        {"type": "user_message", "content": content, "timestamp": now},
    )
    meta = get_agent_meta(session_id, agent_id)
    meta.updated_at = now
    _atomic_write_json(agent_dir(session_id, agent_id) / "meta.json", meta.model_dump())
    append_session_transcript(
        session_id,
        {
            "type": "agent_message",
            "content": content,
            "agent_id": agent_id,
            "timestamp": now,
        },
    )
    return entry


def find_agent_session(agent_id: str) -> str | None:
    root = _sessions_root()
    if not root.exists():
        return None
    for session in root.iterdir():
        if (session / "subagents" / agent_id / "meta.json").exists():
            return session.name
    return None


def save_final_reply(session_id: str, content: str, agent_id: str | None = None) -> dict[str, Any]:
    _require_session_dir(session_id)
    lowered = content.lstrip().lower()
    is_html = lowered.startswith("<!doctype html") or lowered.startswith("<html")
    payload = {
        "content": content,
        "is_html": is_html,
        "agent_id": agent_id,
        "created_at": utc_now(),
    }
    _atomic_write_json(session_dir(session_id) / "reply.json", payload)
    notify("session_changed", session_id=session_id, reply=True)
    return payload


def get_final_reply(session_id: str) -> dict[str, Any] | None:
    path = _require_session_dir(session_id) / "reply.json"
    if not path.is_file():
        return None
    try:
        return _read_json(path)
    except (OSError, ValueError):
        return None


def resolve_session_file(session_id: str, raw_path: str) -> Path:
    base = _require_session_dir(session_id).resolve()
    candidate = (base / raw_path).resolve()
    if not candidate.is_relative_to(base):
        raise ValueError("path escapes session directory")
    if candidate.parts[len(base.parts)] not in ("artifacts", "workspace"):
        raise ValueError("only artifacts/ and workspace/ files are accessible")
    if not candidate.is_file():
        raise FileNotFoundError(f"file not found: {raw_path}")
    return candidate


def get_host_mount_grant(session_id: str) -> dict[str, Any] | None:
    path = _require_session_dir(session_id) / "host_mount_grant.json"
    if not path.is_file():
        return None
    try:
        data = _read_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def set_host_mount_grant(
    session_id: str,
    *,
    mode: str,
    question_id: str,
    answer: str,
) -> dict[str, Any]:
    _require_session_dir(session_id)
    if mode not in ("ro", "rw"):
        raise ValueError(f"invalid mount grant mode: {mode}")
    grant = {
        "mode": mode,
        "question_id": question_id,
        "answer": answer,
        "granted_at": utc_now(),
    }
    _atomic_write_json(
        session_dir(session_id) / "host_mount_grant.json", grant
    )
    notify("session_changed", session_id=session_id, host_mount_granted=mode)
    return grant


def append_usage(session_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    _require_session_dir(session_id)
    _append_jsonl(session_dir(session_id) / "usage.jsonl", entry)
    notify("session_changed", session_id=session_id, usage=True)
    return entry


def get_usage_summary(session_id: str) -> dict[str, Any]:
    _require_session_dir(session_id)
    entries = _read_jsonl(session_dir(session_id) / "usage.jsonl")
    summary: dict[str, Any] = {
        "calls": len(entries),
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cache_hit_tokens": 0,
        "cache_miss_tokens": 0,
        "reasoning_tokens": 0,
        "cost_usd": 0.0,
        "pricing_unknown_calls": 0,
        "currency": "USD",
    }
    for entry in entries:
        for key in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "cache_hit_tokens",
            "cache_miss_tokens",
            "reasoning_tokens",
        ):
            summary[key] += int(entry.get(key) or 0)
        summary["cost_usd"] += float(entry.get("cost_usd") or 0.0)
        if entry.get("pricing_known") is False:
            summary["pricing_unknown_calls"] += 1
    summary["cost_usd"] = round(summary["cost_usd"], 10)
    return summary


def list_artifacts(session_id: str) -> list[dict[str, Any]]:
    base = _require_session_dir(session_id)
    items: list[dict[str, Any]] = []
    for folder in ("artifacts", "workspace"):
        root = base / folder
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(base).as_posix()
            try:
                stat = path.stat()
                items.append(
                    {
                        "path": rel,
                        "size": stat.st_size,
                        "modified_at": datetime.fromtimestamp(
                            stat.st_mtime, tz=timezone.utc
                        ).isoformat(),
                    }
                )
            except OSError:
                continue
            if len(items) >= 500:
                return items
    return items


def roadmap_from_nodes(nodes: list[RoadmapNode]) -> Roadmap:
    return Roadmap(nodes=nodes)
