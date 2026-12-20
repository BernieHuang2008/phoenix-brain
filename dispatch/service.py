from __future__ import annotations

import json
from typing import Any

from ai import billing
from ai.client import chat_completion_message
from ai.models import ModelConfig
from ai.prompts import load_prompt
from ai.store import get_default_model, get_model
from sessions import store as session_store
from sessions.models import utc_now

DISPATCH_SYSTEM_PROMPT = load_prompt("dispatch/prompts/dispatch_system.md")


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


async def dispatch_message(message: str, model_id: str | None = None) -> dict[str, Any]:
    if model_id:
        config: ModelConfig = get_model(model_id)
    else:
        config = get_default_model()

    reply = await chat_completion_message(
        config,
        [
            {"role": "system", "content": DISPATCH_SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ],
    )
    raw = str(reply.get("content") or "")
    parsed = _extract_json(raw)

    if not parsed or parsed.get("kind") == "chat":
        answer = parsed.get("answer") if parsed else raw
        return {
            "kind": "chat",
            "answer": str(answer or raw),
            "model": config.name,
        }

    title = str(parsed.get("title") or message[:24]).strip()
    goal = str(parsed.get("goal") or message).strip()
    session = session_store.create_session(title=title, goal=goal, tags=["dispatched"])
    leader = session_store.create_agent(
        session.id,
        role="leader",
        model_id=model_id,
        status="idle",
        created_at=utc_now(),
    )
    session = session_store.set_session_leader(session.id, leader.id)
    session_store.append_session_transcript(
        session.id,
        {
            "type": "dispatch",
            "content": message,
            "model": config.name,
            "timestamp": utc_now(),
        },
    )

    billing.record_usage(session.id, None, config, reply)
    from sub_agent.runtime import runner

    runner.submit_user_message(
        session.id, leader.id, message, model_id=model_id
    )

    return {
        "kind": "task",
        "session": session.model_dump(),
        "leader": {
            "id": leader.id,
            "role": leader.role,
            "status": leader.status,
        },
        "model": config.name,
    }
