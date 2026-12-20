from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from config import agent_timeout_seconds
from sessions import mailbox, store as session_store
from sessions.models import AgentSummary, TranscriptEntry, utc_now
from sub_agent.isolation import service as isolation_service
from sub_agent.runtime.loop import run_agent_turn

AgentKey = tuple[str, str]

_tasks: dict[AgentKey, asyncio.Task[Any]] = {}
_model_overrides: dict[AgentKey, str | None] = {}


def _pending_path(session_id: str, agent_id: str) -> Path:
    return session_store.agent_dir(session_id, agent_id) / "pending.json"


def _read_pending(session_id: str, agent_id: str) -> list[str]:
    path = _pending_path(session_id, agent_id)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def _write_pending(session_id: str, agent_id: str, items: list[str]) -> None:
    path = _pending_path(session_id, agent_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("pending.json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _has_pending(session_id: str, agent_id: str) -> bool:
    return bool(_read_pending(session_id, agent_id))


def _clear_pending(session_id: str, agent_id: str) -> None:
    try:
        _write_pending(session_id, agent_id, [])
    except OSError:
        pass


def _notify_parent_event(meta: Any, event_type: str, **fields: Any) -> None:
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


def is_running(session_id: str, agent_id: str) -> bool:
    task = _tasks.get((session_id, agent_id))
    return bool(task and not task.done())


def _schedule(session_id: str, agent_id: str, model_id: str | None) -> None:
    key = (session_id, agent_id)
    existing = _tasks.get(key)
    if existing and not existing.done():
        return
    _tasks[key] = asyncio.create_task(
        _worker(session_id, agent_id, model_id),
        name=f"agent-{agent_id[:8]}",
    )


def submit_user_message(
    session_id: str,
    agent_id: str,
    content: str,
    *,
    model_id: str | None = None,
) -> TranscriptEntry:
    entry = session_store.send_message_to_agent(session_id, agent_id, content)
    key = (session_id, agent_id)
    pending = _read_pending(session_id, agent_id)
    pending.append(content)
    _write_pending(session_id, agent_id, pending)
    if model_id:
        _model_overrides[key] = model_id
    _schedule(session_id, agent_id, model_id or _model_overrides.get(key))
    return entry


def start_agent(
    session_id: str, agent_id: str, *, model_id: str | None = None
) -> None:
    session_store.get_agent_meta(session_id, agent_id)
    key = (session_id, agent_id)
    if model_id:
        _model_overrides[key] = model_id
    _schedule(session_id, agent_id, model_id or _model_overrides.get(key))


async def _cleanup(session_id: str, agent_id: str) -> None:
    try:
        from tools.browser import close_browser

        await close_browser(session_id, agent_id)
    except Exception:  # noqa: BLE001
        pass
    try:
        await asyncio.to_thread(
            isolation_service.cleanup_agent_container, session_id, agent_id
        )
    except Exception:  # noqa: BLE001
        pass


def _record_terminal(
    session_id: str, agent_id: str, status: str, message: str, event_type: str
) -> None:
    try:
        meta = session_store.get_agent_meta(session_id, agent_id)
    except FileNotFoundError:
        return
    try:
        session_store.append_agent_transcript(
            session_id,
            agent_id,
            {"type": event_type, "content": message, "timestamp": utc_now()},
        )
        session_store.set_agent_status(session_id, agent_id, status)
        session_store.append_session_transcript(
            session_id,
            {
                "type": f"agent_{event_type}",
                "content": message,
                "agent_id": agent_id,
                "timestamp": utc_now(),
            },
        )
        _notify_parent_event(meta, event_type, error=message, status=status)
    except Exception:  # noqa: BLE001
        pass


async def cancel_agent(session_id: str, agent_id: str) -> AgentSummary:
    meta = session_store.get_agent_meta(session_id, agent_id)
    if meta.status in ("done", "failed", "cancelled", "max_rounds"):
        return session_store.get_agent_detail(session_id, agent_id).agent
    key = (session_id, agent_id)
    task = _tasks.get(key)
    _clear_pending(session_id, agent_id)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    _record_terminal(
        session_id, agent_id, "cancelled", "cancelled by request", "cancelled"
    )
    await _cleanup(session_id, agent_id)
    _tasks.pop(key, None)
    _model_overrides.pop(key, None)
    return session_store.get_agent_detail(session_id, agent_id).agent


async def _worker(session_id: str, agent_id: str, model_id: str | None) -> None:
    key = (session_id, agent_id)
    try:
        first = True
        while True:
            pending = _read_pending(session_id, agent_id)
            if pending:
                _write_pending(session_id, agent_id, [])
            if first and not pending:
                meta = session_store.get_agent_meta(session_id, agent_id)
                if meta.status in (
                    "paused",
                    "failed",
                    "waiting_input",
                    "waiting_human",
                    "cancelled",
                    "max_rounds",
                ):
                    return
            first = False
            timeout = agent_timeout_seconds()
            try:
                outcome = await asyncio.wait_for(
                    run_agent_turn(
                        session_id,
                        agent_id,
                        new_user_messages=pending or None,
                        model_id=model_id,
                    ),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                _record_terminal(
                    session_id,
                    agent_id,
                    "failed",
                    f"agent timed out after {timeout:g}s",
                    "timeout",
                )
                await _cleanup(session_id, agent_id)
                return

            if outcome in ("paused", "waiting_input", "waiting_human"):
                return
            if outcome in ("failed", "max_rounds"):
                await _cleanup(session_id, agent_id)
                return
            if _has_pending(session_id, agent_id):
                continue
            await _cleanup(session_id, agent_id)
            return
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        _record_terminal(
            session_id, agent_id, "failed", f"runner error: {exc}", "error"
        )
        await _cleanup(session_id, agent_id)
    finally:
        _tasks.pop(key, None)
        _model_overrides.pop(key, None)


async def wait_for_agent(session_id: str, agent_id: str) -> None:
    task = _tasks.get((session_id, agent_id))
    if task:
        await task
