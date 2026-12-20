from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentSummary(BaseModel):
    id: str
    display_name: str
    status: str = "idle"
    expert_name: str | None = None
    role: str = "subagent"
    node_id: str | None = None
    max_rounds: int | None = None


class SessionMeta(BaseModel):
    id: str
    title: str
    goal: str = ""
    status: str = "active"
    created_at: str
    updated_at: str
    project: str | None = None
    tags: list[str] = Field(default_factory=list)
    leader_agent_id: str | None = None


class RoadmapNode(BaseModel):
    id: str
    title: str
    description: str = ""
    status: Literal["pending", "working", "failed", "done"] = "pending"
    agent_ids: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    position: dict[str, float] | None = None


class Roadmap(BaseModel):
    nodes: list[RoadmapNode] = Field(default_factory=list)


class RoadmapNodeView(RoadmapNode):
    agents: list[AgentSummary] = Field(default_factory=list)


class RoadmapView(BaseModel):
    nodes: list[RoadmapNodeView] = Field(default_factory=list)


class AgentMeta(BaseModel):
    id: str
    session_id: str
    expert_name: str | None = None
    role: str = "subagent"
    status: Literal[
        "idle",
        "working",
        "paused",
        "failed",
        "done",
        "waiting_input",
        "waiting_human",
        "cancelled",
        "max_rounds",
    ] = "idle"
    created_at: str
    updated_at: str
    parent_agent_id: str | None = None
    node_id: str | None = None
    max_rounds: int | None = None
    expertise_id: str | None = None
    model_id: str | None = None
    environment: dict | None = None


class TranscriptEntry(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str
    content: str = ""
    timestamp: str


class SessionCreate(BaseModel):
    title: str
    goal: str = ""
    project: str | None = None
    tags: list[str] = Field(default_factory=list)


class SessionUpdate(BaseModel):
    title: str | None = None
    goal: str | None = None


class MessageCreate(BaseModel):
    content: str
    model_id: str | None = None


class AgentRunRequest(BaseModel):
    model_id: str | None = None


class Question(BaseModel):
    id: str
    session_id: str
    leader_id: str | None = None
    agent_id: str | None = None
    question: str
    context: str = ""
    options: list[str] = Field(default_factory=list)
    blocking: bool = True
    status: Literal["pending", "answered", "cancelled"] = "pending"
    answer: str = ""
    created_at: str
    answered_at: str | None = None
    kind: str = "human_question"
    meta: dict[str, Any] = Field(default_factory=dict)


class QuestionAnswer(BaseModel):
    answer: str


class AgentDetailResponse(BaseModel):
    agent: AgentSummary
    meta: AgentMeta
    transcript: list[TranscriptEntry]


class SessionDetail(BaseModel):
    session: SessionMeta
    roadmap: RoadmapView
    agents: list[AgentSummary]
