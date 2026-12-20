from __future__ import annotations

import json
import uuid
from typing import Any
from pathlib import Path

from config import data_dir, ensure_data_layout
from sessions import store
from realtime import notify
from sessions.models import Question, utc_now


def _questions_path(session_id: str) -> Path:
    ensure_data_layout()
    path = data_dir() / "sessions" / session_id / "questions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _append(question: Question) -> None:
    path = _questions_path(question.session_id)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(question.model_dump(), ensure_ascii=False) + "\n")
    notify("question_changed", session_id=question.session_id, question_id=question.id)


def _load(session_id: str) -> list[Question]:
    path = data_dir() / "sessions" / session_id / "questions.jsonl"
    if not path.exists():
        return []
    by_id: dict[str, Question] = {}
    order: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            question = Question.model_validate(json.loads(line))
        except ValueError:
            continue
        if question.id not in by_id:
            order.append(question.id)
        by_id[question.id] = question
    return [by_id[qid] for qid in order]


def create_question(
    session_id: str,
    *,
    question: str,
    leader_id: str | None = None,
    agent_id: str | None = None,
    context: str = "",
    options: list[str] | None = None,
    blocking: bool = True,
    kind: str = "human_question",
    meta: dict[str, Any] | None = None,
) -> Question:
    store.get_session(session_id)
    item = Question(
        id=str(uuid.uuid4()),
        session_id=session_id,
        leader_id=leader_id,
        agent_id=agent_id,
        question=question.strip(),
        context=context.strip(),
        options=[str(option) for option in (options or [])],
        blocking=blocking,
        status="pending",
        answer="",
        created_at=utc_now(),
        answered_at=None,
        kind=kind,
        meta=meta or {},
    )
    _append(item)
    return item


def get_question(session_id: str, question_id: str) -> Question:
    for item in _load(session_id):
        if item.id == question_id:
            return item
    raise FileNotFoundError(f"question not found: {question_id}")


def list_questions(session_id: str, status: str | None = None) -> list[Question]:
    store.get_session(session_id)
    items = _load(session_id)
    if status:
        items = [item for item in items if item.status == status]
    return items


def list_all_questions(status: str | None = None) -> list[Question]:
    ensure_data_layout()
    sessions_dir = data_dir() / "sessions"
    items: list[Question] = []
    if not sessions_dir.exists():
        return items
    for child in sessions_dir.iterdir():
        if not child.is_dir():
            continue
        q_path = child / "questions.jsonl"
        if not q_path.exists():
            continue
        try:
            session_items = _load(child.name)
        except OSError:
            continue
        items.extend(
            item for item in session_items if not status or item.status == status
        )
    items.sort(key=lambda item: item.created_at)
    return items


def answer_question(session_id: str, question_id: str, answer: str) -> Question:
    item = get_question(session_id, question_id)
    if item.status != "pending":
        raise ValueError(f"question is already {item.status}")
    cleaned = answer.strip()
    if not cleaned:
        raise ValueError("answer must not be empty")
    item.status = "answered"
    item.answer = cleaned
    item.answered_at = utc_now()
    _append(item)
    return item


def cancel_question(session_id: str, question_id: str) -> Question:
    item = get_question(session_id, question_id)
    if item.status == "pending":
        item.status = "cancelled"
        item.answered_at = utc_now()
        _append(item)
    return item
