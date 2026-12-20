from __future__ import annotations

import mimetypes
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from config import data_dir
from sessions import permissions, questions, store
from sessions.models import (
    AgentDetailResponse,
    AgentRunRequest,
    AgentSummary,
    MessageCreate,
    Question,
    QuestionAnswer,
    RoadmapView,
    SessionCreate,
    SessionDetail,
    SessionMeta,
    SessionUpdate,
    TranscriptEntry,
    utc_now,
)
from sub_agent.runtime import runner

router = APIRouter(prefix="/api")


def _not_found(exc: FileNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


@router.get("/health")
def health() -> dict[str, object]:
    docker_ok = False
    try:
        from sub_agent.isolation.docker import get_client

        get_client().ping()
        docker_ok = True
    except Exception:  # noqa: BLE001
        docker_ok = False
    return {"status": "ok", "data_dir": str(data_dir()), "docker": docker_ok}


@router.get("/sessions", response_model=list[SessionMeta])
def list_sessions() -> list[SessionMeta]:
    return store.list_sessions()


@router.post("/sessions", response_model=SessionMeta)
def create_session(payload: SessionCreate) -> SessionMeta:
    return store.create_session(
        title=payload.title,
        goal=payload.goal,
        project=payload.project,
        tags=payload.tags,
    )


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(session_id: str) -> SessionDetail:
    try:
        return store.get_session_detail(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.patch("/sessions/{session_id}", response_model=SessionMeta)
def update_session(session_id: str, payload: SessionUpdate) -> SessionMeta:
    try:
        return store.update_session(
            session_id, title=payload.title, goal=payload.goal
        )
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/roadmap", response_model=RoadmapView)
def get_roadmap(session_id: str) -> RoadmapView:
    try:
        return store.get_session_detail(session_id).roadmap
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/sessions/{session_id}/usage")
def get_session_usage(session_id: str) -> dict:
    try:
        return store.get_usage_summary(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/sessions/{session_id}/reply")
def get_final_reply(session_id: str) -> dict | None:
    try:
        return store.get_final_reply(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/sessions/{session_id}/artifacts/download")
def download_artifact(
    session_id: str, path: str, inline: bool = False
) -> FileResponse:
    try:
        target = store.resolve_session_file(session_id, path)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return FileResponse(
        path=target,
        filename=target.name,
        media_type=media_type,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.get("/sessions/{session_id}/artifacts")
def list_artifacts(session_id: str) -> list[dict]:
    try:
        return store.list_artifacts(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/sessions/{session_id}/roadmap/history")
def get_roadmap_history(session_id: str) -> list[dict]:
    try:
        return store.get_roadmap_history(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/questions", response_model=list[Question])
def list_all_questions(status: str | None = None) -> list[Question]:
    return questions.list_all_questions(status)


@router.get("/sessions/{session_id}/questions", response_model=list[Question])
def list_session_questions(
    session_id: str, status: str | None = None
) -> list[Question]:
    try:
        return questions.list_questions(session_id, status)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post(
    "/sessions/{session_id}/questions/{question_id}/answer",
    response_model=Question,
)
async def answer_question(
    session_id: str, question_id: str, payload: QuestionAnswer
) -> Question:
    try:
        item = questions.answer_question(session_id, question_id, payload.answer)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    store.append_session_transcript(
        session_id,
        {
            "type": "question_answered",
            "content": item.answer,
            "question_id": item.id,
            "timestamp": utc_now(),
        },
    )
    granted_mode: str | None = None
    if item.kind == "host_mount_request":
        granted_mode = permissions.apply_host_mount_answer(
            session_id, item, item.answer
        )

    leader_id = item.leader_id
    if not leader_id:
        leader = store.get_leader_meta(session_id)
        leader_id = leader.id if leader else None
    if leader_id:
        try:
            leader = store.get_agent_meta(session_id, leader_id)
            decision_line = ""
            if item.kind == "host_mount_request":
                decision_line = (
                    f"\nHost mount decision: granted {granted_mode}"
                    if granted_mode
                    else "\nHost mount decision: denied"
                )
            runner.submit_user_message(
                session_id,
                leader_id,
                (
                    f"Human answered question {item.id}.\n"
                    f"Question: {item.question}\n"
                    f"Answer: {item.answer}"
                    f"{decision_line}"
                ),
                model_id=leader.model_id,
            )
        except FileNotFoundError:
            pass
    return item


@router.get("/agents/{session_id}/{agent_id}", response_model=AgentDetailResponse)
def get_agent(session_id: str, agent_id: str) -> AgentDetailResponse:
    try:
        return store.get_agent_detail(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post(
    "/agents/{session_id}/{agent_id}/pause", response_model=AgentSummary
)
def pause_agent(session_id: str, agent_id: str) -> AgentSummary:
    try:
        return store.pause_agent(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post(
    "/agents/{session_id}/{agent_id}/resume", response_model=AgentSummary
)
async def resume_agent(session_id: str, agent_id: str) -> AgentSummary:
    try:
        summary = store.resume_agent(session_id, agent_id)
        if summary.status == "working":
            runner.start_agent(session_id, agent_id)
        return summary
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post(
    "/agents/{session_id}/{agent_id}/cancel", response_model=AgentSummary
)
async def cancel_agent(session_id: str, agent_id: str) -> AgentSummary:
    try:
        return await runner.cancel_agent(session_id, agent_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post("/sessions/{session_id}/cancel")
async def cancel_session(session_id: str) -> dict[str, object]:
    try:
        store.get_session(session_id)
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    cancelled: list[str] = []
    for meta in store.list_agents(session_id):
        if meta.status in (
            "idle",
            "working",
            "paused",
            "waiting_input",
            "waiting_human",
        ):
            try:
                await runner.cancel_agent(session_id, meta.id)
                cancelled.append(meta.id)
            except FileNotFoundError:
                continue
    store.set_session_status(session_id, "cancelled")
    return {"ok": True, "cancelled_agents": cancelled}


@router.post("/agents/{session_id}/{agent_id}/run")
async def run_agent(
    session_id: str,
    agent_id: str,
    payload: AgentRunRequest | None = None,
) -> dict[str, str]:
    try:
        runner.start_agent(
            session_id, agent_id, model_id=payload.model_id if payload else None
        )
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
    return {"status": "started"}


@router.post(
    "/agents/{session_id}/{agent_id}/messages", response_model=TranscriptEntry
)
async def send_message(
    session_id: str, agent_id: str, payload: MessageCreate
) -> TranscriptEntry:
    try:
        return runner.submit_user_message(
            session_id,
            agent_id,
            payload.content,
            model_id=payload.model_id,
        )
    except FileNotFoundError as exc:
        raise _not_found(exc) from exc
