from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from config import data_dir, ensure_data_layout
from sessions.models import utc_now


def _inbox_dir(session_id: str) -> Path:
    ensure_data_layout()
    path = data_dir() / "sessions" / session_id / "inbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


def inbox_path(session_id: str, recipient_id: str) -> Path:
    return _inbox_dir(session_id) / f"{recipient_id}.jsonl"


def cursor_path(session_id: str, recipient_id: str) -> Path:
    return _inbox_dir(session_id) / f"{recipient_id}.cursor.json"


def append_event(
    session_id: str, recipient_id: str, event: dict[str, Any]
) -> dict[str, Any]:
    payload = {
        "id": str(uuid.uuid4()),
        "timestamp": utc_now(),
        **event,
    }
    with inbox_path(session_id, recipient_id).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return payload


def _read_cursor(session_id: str, recipient_id: str) -> int:
    path = cursor_path(session_id, recipient_id)
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data.get("cursor", 0))
    except (OSError, ValueError, TypeError):
        return 0


def _write_cursor(session_id: str, recipient_id: str, cursor: int) -> None:
    path = cursor_path(session_id, recipient_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"cursor": cursor}, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def read_unread(
    session_id: str, recipient_id: str, *, advance: bool = False
) -> list[dict[str, Any]]:
    path = inbox_path(session_id, recipient_id)
    if not path.exists():
        return []
    lines = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    cursor = _read_cursor(session_id, recipient_id)
    unread = lines[cursor:]
    if advance and unread:
        _write_cursor(session_id, recipient_id, len(lines))
    return unread
