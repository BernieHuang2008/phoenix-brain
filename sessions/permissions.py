from __future__ import annotations

from sessions import store
from sessions.models import Question


def parse_host_mount_answer(answer: str, requested_mode: str = "ro") -> str | None:
    low = answer.strip().lower()
    if not low:
        return None
    deny_tokens = ("拒绝", "不允许", "不同意", "deny", "refuse", "reject", "not allow", "no")
    if any(token in low for token in deny_tokens):
        return None
    if any(
        token in low
        for token in ("允许读写", "读写挂载", "读写", "read-write", "readwrite", "read/write", " rw ", "=rw", "(rw)")
    ):
        return "rw"
    if any(
        token in low
        for token in ("允许只读", "只读挂载", "只读", "read-only", "readonly", "read only", " ro ", "=ro", "(ro)")
    ):
        return "ro"
    allow_tokens = ("允许", "同意", "可以", "ok", "allow", "yes", "approve")
    if any(token in low for token in allow_tokens):
        return "rw" if requested_mode == "rw" else "ro"
    return None


def apply_host_mount_answer(
    session_id: str, question: Question, answer: str
) -> str | None:
    requested_mode = str((question.meta or {}).get("requested_mode") or "ro")
    granted = parse_host_mount_answer(answer, requested_mode)
    if granted:
        store.set_host_mount_grant(
            session_id,
            mode=granted,
            question_id=question.id,
            answer=answer,
        )
        store.append_session_transcript(
            session_id,
            {
                "type": "host_mount_granted",
                "content": f"mode={granted}",
                "question_id": question.id,
                "mode": granted,
                "requested_mode": requested_mode,
                "timestamp": store.utc_now(),
            },
        )
    else:
        store.append_session_transcript(
            session_id,
            {
                "type": "host_mount_denied",
                "content": answer,
                "question_id": question.id,
                "requested_mode": requested_mode,
                "timestamp": store.utc_now(),
            },
        )
    return granted
