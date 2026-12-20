from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from ai import billing
from ai.client import chat_completion_message
from ai.prompts import load_prompt, render_template
from ai.store import get_default_model, get_model
from config import data_dir
from memory import expertise
from sessions import store as session_store
from skills import registry as skill_registry
from sessions.models import utc_now

REFLECTION_PROMPT_PATH = "memory/prompts/reflection.md"
_tasks: dict[str, asyncio.Task[Any]] = {}


def _reflection_path(session_id: str) -> Path:
    return data_dir() / "sessions" / session_id / "reflection.json"


def _write_result(session_id: str, payload: dict[str, Any]) -> None:
    path = _reflection_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def get_reflection(session_id: str) -> dict[str, Any] | None:
    session_store.get_session(session_id)
    path = _reflection_path(session_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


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


def _build_values(session_id: str) -> dict[str, str]:
    session = session_store.get_session(session_id)
    agents = session_store.list_agent_summaries(session_id)
    summary = ""
    leader = session_store.get_leader_meta(session_id)
    target_id = leader.id if leader else (agents[0].id if agents else None)
    if target_id:
        try:
            detail = session_store.get_agent_detail(session_id, target_id)
            for entry in reversed(detail.transcript):
                if entry.type == "assistant_message" and entry.content.strip():
                    summary = entry.content.strip()
                    break
        except FileNotFoundError:
            pass
    if not summary:
        summary = "(no final report recorded)"
    history = session_store.get_roadmap_history(session_id)
    history_lines = []
    for item in history[-8:]:
        history_lines.append(
            f"v{item.get('version')}: reason={item.get('reason') or '-'} "
            f"ops={json.dumps(item.get('operations') or [], ensure_ascii=False)}"
        )
    agents_lines = [
        f"- {agent.display_name} ({agent.role}) status={agent.status} node={agent.node_id or '-'}"
        for agent in agents
    ]
    return {
        "SESSION_TITLE": session.title,
        "SESSION_GOAL": session.goal or "(no description)",
        "SESSION_SUMMARY": summary[:6000],
        "ROADMAP_HISTORY": "\n".join(history_lines) or "(none)",
        "AGENTS": "\n".join(agents_lines) or "(none)",
        "EXISTING_EXPERTISE": expertise.catalog_text(),
    }


async def run_reflection(
    session_id: str, model_id: str | None = None
) -> dict[str, Any]:
    session_store.get_session(session_id)
    values = _build_values(session_id)
    template = load_prompt(REFLECTION_PROMPT_PATH)
    prompt = render_template(template, values)
    try:
        config = get_model(model_id) if model_id else get_default_model()
        reply = await chat_completion_message(
            config,
            [
                {"role": "system", "content": prompt},
                {"role": "user", "content": "Return the reflection JSON now."},
            ],
        )
        billing.record_usage(session_id, "reflection", config, reply)
        raw = str(reply.get("content") or "")
        parsed = _extract_json(raw)
        if parsed is None:
            raise ValueError("reflection did not return valid JSON")
        action = str(parsed.get("action") or "none").strip().lower()
        result: dict[str, Any] = {
            "timestamp": utc_now(),
            "status": "ok",
            "model": config.name,
            "action": action,
            "expertise_id": parsed.get("expertise_id"),
            "raw": parsed,
        }
        if action in ("create", "update"):
            expertise_id = str(parsed.get("expertise_id") or "").strip()
            if not expertise_id:
                raise ValueError("reflection action requires expertise_id")
            guide = str(parsed.get("guide") or "").strip()
            name = str(parsed.get("name") or expertise_id).strip()
            description = str(parsed.get("description") or "").strip()
            tags = [str(t) for t in (parsed.get("tags") or []) if str(t).strip()]
            triggers = [
                str(t) for t in (parsed.get("triggers") or []) if str(t).strip()
            ]
            project = parsed.get("project") or None
            env = parsed.get("environment")
            if not isinstance(env, dict):
                env = None
            exists = False
            try:
                expertise.get_expertise(expertise_id)
                exists = True
            except (FileNotFoundError, ValueError):
                exists = False
            if exists:
                detail = expertise.update_expertise(
                    expertise_id,
                    {
                        "name": name,
                        "description": description,
                        "tags": tags,
                        "triggers": triggers,
                        "project": project,
                        "guide": guide,
                        "environment": env,
                    },
                )
                applied = "update"
            else:
                detail = expertise.create_expertise(
                    {
                        "id": expertise_id,
                        "name": name,
                        "description": description,
                        "tags": tags,
                        "triggers": triggers,
                        "project": project,
                        "guide": guide,
                        "environment": env,
                    }
                )
                applied = "create"
            result["applied"] = applied
            result["expertise_id"] = detail.id
            session_store.append_session_transcript(
                session_id,
                {
                    "type": "reflection",
                    "content": f"{applied} expertise {detail.id}",
                    "expertise_id": detail.id,
                    "timestamp": utc_now(),
                },
            )
        else:
            result["action"] = "none"

        skill_raw = parsed.get("skill")
        if isinstance(skill_raw, dict):
            skill_action = str(skill_raw.get("action") or "none").strip().lower()
            skill_name = str(skill_raw.get("name") or "").strip()
            if skill_action in ("create", "update") and skill_name:
                skill_payload = {
                    "description": str(skill_raw.get("description") or "").strip(),
                    "when_to_use": str(skill_raw.get("when_to_use") or "").strip(),
                    "body": str(skill_raw.get("body") or "").strip(),
                }
                try:
                    skill_registry.get_skill(skill_name)
                    skill_exists = True
                except (FileNotFoundError, ValueError):
                    skill_exists = False
                if skill_exists:
                    skill_detail = skill_registry.update_skill(
                        skill_name, skill_payload
                    )
                    skill_applied = "update"
                else:
                    skill_detail = skill_registry.create_skill(
                        {"name": skill_name, **skill_payload}
                    )
                    skill_applied = "create"
                result["skill_action"] = skill_applied
                result["skill_name"] = skill_detail.name
                session_store.append_session_transcript(
                    session_id,
                    {
                        "type": "reflection",
                        "content": f"{skill_applied} skill {skill_detail.name}",
                        "skill_name": skill_detail.name,
                        "timestamp": utc_now(),
                    },
                )
        _write_result(session_id, result)
        return result
    except Exception as exc:  # noqa: BLE001
        result = {
            "timestamp": utc_now(),
            "status": "error",
            "error": str(exc),
        }
        _write_result(session_id, result)
        session_store.append_session_transcript(
            session_id,
            {
                "type": "reflection_error",
                "content": str(exc),
                "timestamp": utc_now(),
            },
        )
        return result


def schedule_reflection(session_id: str, model_id: str | None = None) -> bool:
    if os.getenv("REFLECTION_ENABLED", "1").lower() in ("0", "false", "no"):
        return False
    if session_id in _tasks and not _tasks[session_id].done():
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    task = loop.create_task(
        run_reflection(session_id, model_id), name=f"reflection-{session_id[:8]}"
    )
    _tasks[session_id] = task

    def _cleanup(_: asyncio.Task[Any]) -> None:
        _tasks.pop(session_id, None)

    task.add_done_callback(_cleanup)
    return True


async def wait_for_reflection(session_id: str) -> None:
    task = _tasks.get(session_id)
    if task:
        await task
