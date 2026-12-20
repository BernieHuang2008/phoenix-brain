from __future__ import annotations

import asyncio
import json

from config import data_dir
from memory import expertise, index, reflection
from skills import loader as skill_loader
from skills import registry as skill_registry
from tools.builtin import build_default_registry
from tools.leader import build_leader_registry
from tools.registry import ToolContext
from sessions import store


def test_expertise_crud_and_search():
    created = expertise.create_expertise(
        {
            "id": "bluetooth-test",
            "name": "Bluetooth Troubleshooting",
            "description": "Fix bluetooth audio disconnects on ubuntu",
            "tags": ["bluetooth", "ubuntu"],
            "triggers": ["蓝牙断连"],
            "guide": "Use bluetoothctl and disable USB autosuspend.",
            "environment": {"image": "ubuntu:24.04", "packages": ["bluez"]},
        }
    )
    assert created.kind == "domain"
    assert expertise.get_expertise("bluetooth-test").environment["packages"] == ["bluez"]
    assert [m.id for m in index.search_expertise("bluetooth audio")] == ["bluetooth-test"]
    updated = expertise.update_expertise("bluetooth-test", {"description": "Updated"})
    assert updated.description == "Updated"
    assert expertise.get_expertise("bluetooth-test").description == "Updated"
    expertise.delete_expertise("bluetooth-test")
    assert expertise.list_expertise() == []


def test_embedding_provider_dispatch(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_BASE", "http://example.invalid/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-test")
    monkeypatch.setattr(
        index,
        "_embed_api",
        lambda texts, base, key, model: [[1.0, 0.0] for _ in texts],
    )
    vectors, provider = index.embed_texts(["hello"])
    assert provider == "api:embed-test"
    assert vectors == [[1.0, 0.0]]


def test_skills_crud_and_load_tool():
    detail = skill_registry.create_skill(
        {
            "name": "demo-skill",
            "description": "Demo skill",
            "when_to_use": "testing",
            "body": "# Steps\nDo it carefully",
            "scripts": {"run.sh": "echo hi"},
        }
    )
    assert detail.name == "demo-skill"
    metas = {s.name: s for s in skill_registry.list_skills()}
    assert "run.sh" in metas["demo-skill"].scripts
    assert "Do it carefully" in skill_loader.load_skill("demo-skill")
    assert skill_loader.load_skill("demo-skill", "scripts/run.sh") == "echo hi"
    ctx = ToolContext(session_id="s", agent_id="a", workspace=data_dir() / "tmp")
    out = asyncio.run(
        build_default_registry().execute("load_skill", {"name": "demo-skill"}, ctx)
    )
    assert "Skill: demo-skill" in out
    skill_registry.update_skill("demo-skill", {"description": "Updated"})
    assert skill_registry.get_skill("demo-skill").description == "Updated"
    skill_registry.delete_skill("demo-skill")
    assert 'demo-skill' not in {s.name for s in skill_registry.list_skills()}


def test_leader_skill_tools(monkeypatch):
    session = store.create_session(title="Skill save test", goal="save skill")
    leader = store.create_agent(session.id, role="leader")
    store.set_session_leader(session.id, leader.id)
    ctx = ToolContext(
        session_id=session.id,
        agent_id=leader.id,
        workspace=session_store_dir(session.id) / "workspace",
    )
    registry = build_leader_registry()
    assert "save_skill" in registry.names()
    out = asyncio.run(
        registry.execute(
            "save_skill",
            {
                "name": "leader-saved",
                "description": "Saved by leader",
                "when_to_use": "when needed",
                "body": "Step 1",
            },
            ctx,
        )
    )
    assert '"applied": "create"' in out
    assert skill_registry.get_skill("leader-saved").body == "Step 1"
    out = asyncio.run(
        registry.execute("save_skill", {"name": "leader-saved", "body": "Step 2"}, ctx)
    )
    assert '"applied": "update"' in out
    assert skill_registry.get_skill("leader-saved").body == "Step 2"
    asyncio.run(registry.execute("delete_skill", {"name": "leader-saved"}, ctx))
    assert 'demo-skill' not in {s.name for s in skill_registry.list_skills()}


def test_leader_run_reflection_tool(monkeypatch):
    async def fake_chat(config, messages, **kwargs):
        return {
            "role": "assistant",
            "content": json.dumps({"action": "none"}),
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(reflection, "chat_completion_message", fake_chat)
    from ai import store as model_store
    from ai.models import ModelCreate

    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="https://example.com/v1", model="mock")
    )
    session = store.create_session(title="Leader reflect", goal="reflect tool")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    ctx = ToolContext(
        session_id=session.id,
        agent_id=leader.id,
        workspace=session_store_dir(session.id) / "workspace",
    )
    registry = build_leader_registry()
    assert "run_reflection" in registry.names()
    out = asyncio.run(registry.execute("run_reflection", {}, ctx))
    assert '"ok": true' in out
    assert reflection.get_reflection(session.id)["status"] == "ok"


def session_store_dir(session_id: str):
    from sessions import store

    return store.session_dir(session_id)


def test_reflection_creates_expertise_and_skill(monkeypatch):
    async def fake_chat(config, messages, **kwargs):
        payload = {
            "action": "create",
            "expertise_id": "reflection-test",
            "name": "Reflection Test",
            "description": "Test expertise",
            "tags": ["test"],
            "triggers": ["reflect"],
            "project": None,
            "guide": "# Guide\nStep 1",
            "environment": {"image": "ubuntu:24.04", "packages": ["curl"]},
            "skill": {
                "action": "create",
                "name": "reflection-skill",
                "description": "Generated skill",
                "when_to_use": "when reflecting",
                "body": "## Instructions\nDo the thing",
            },
        }
        return {
            "role": "assistant",
            "content": json.dumps(payload),
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(reflection, "chat_completion_message", fake_chat)
    from ai import store as model_store
    from ai.models import ModelCreate

    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="https://example.com/v1", model="mock")
    )
    session = store.create_session(title="Reflect me", goal="learn")
    result = asyncio.run(reflection.run_reflection(session.id, model.id))
    assert result["status"] == "ok"
    assert result["applied"] == "create"
    assert result["skill_action"] == "create"
    assert expertise.get_expertise("reflection-test").guide.startswith("# Guide")
    assert skill_registry.get_skill("reflection-skill").body.startswith("## Instructions")
