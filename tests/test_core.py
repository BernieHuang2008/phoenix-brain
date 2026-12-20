from __future__ import annotations

import json

import pytest

from ai import store as model_store
from ai.models import ModelCreate, ModelUpdate
from config import data_dir
from sessions import questions, store
from sessions.models import Roadmap, RoadmapNode, utc_now
from sub_agent.definition.merge import (
    EnvironmentOverride,
    EnvironmentSpec,
    Mount,
    ResourceSpec,
    merge_runtime_spec,
)
from sub_agent.definition.naming import (
    agent_display_name,
    classify_expertise_name,
    validate_expertise_name,
)


def test_naming_rules():
    assert validate_expertise_name("bluetooth") == "bluetooth"
    assert classify_expertise_name("docker-networking") == "domain"
    assert classify_expertise_name("P_phoenix_brain") == "project"
    with pytest.raises(ValueError):
        validate_expertise_name("Bad Name")
    assert agent_display_name("bluetooth", "a1b2c3d4") == "bluetooth/a1b2c3"
    assert agent_display_name(None, "abc256de") == "ABC256"


def test_merge_runtime_spec_baseline_and_resources():
    workspace = data_dir() / "sessions" / "s" / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spec = merge_runtime_spec(
        agent_id="agent-123456",
        session_id="s",
        workspace_host=str(workspace),
        expertise=EnvironmentSpec(
            image="ubuntu:24.04",
            packages=["bluez"],
            mounts=[Mount(host=str(workspace), container="/data", mode="ro")],
        ),
        override=EnvironmentOverride(
            image="debian:bookworm-slim",
            packages=["curl"],
            mounts=[Mount(host=str(workspace), container="/workspace", mode="ro")],
            resources=ResourceSpec(memory_mb=1024, cpus=1.5),
        ),
    )
    assert spec.container_name == "phoenix_brain_agent_agent-123456"
    assert spec.image == "debian:bookworm-slim"
    assert spec.packages == ["bluez", "curl"]
    workspace_mount = [m for m in spec.mounts if m.container == "/workspace"][0]
    assert workspace_mount.mode == "rw"
    assert spec.tmpfs == ["/tmp"]
    assert spec.network and spec.allow_package_install
    assert spec.resources.memory_mb == 1024
    assert spec.resources.cpus == 1.5
    assert spec.resources.pids_limit == 512


def test_merge_allows_any_mount_by_default(monkeypatch):
    monkeypatch.delenv("ALLOWED_MOUNT_ROOTS", raising=False)
    workspace = data_dir() / "sessions" / "s" / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spec = merge_runtime_spec(
        agent_id="a",
        session_id="s",
        workspace_host=str(workspace),
        expertise=EnvironmentSpec(
            mounts=[Mount(host="/etc/os-release", container="/host/os-release", mode="ro")]
        ),
    )
    assert any(m.container == "/host/os-release" for m in spec.mounts)


def test_merge_rejects_outside_mount_when_whitelist_enabled(monkeypatch):
    workspace = data_dir() / "sessions" / "s" / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ALLOWED_MOUNT_ROOTS", str(workspace.parent))
    with pytest.raises(ValueError):
        merge_runtime_spec(
            agent_id="a",
            session_id="s",
            workspace_host=str(workspace),
            expertise=EnvironmentSpec(
                mounts=[Mount(host="/etc", container="/etc", mode="ro")]
            ),
        )


def test_session_roadmap_questions_and_artifacts():
    session = store.create_session(title="Demo", goal="goal")
    assert session.id
    updated = store.update_session(session.id, title="Renamed", goal="New goal")
    assert updated.title == "Renamed" and updated.goal == "New goal"

    roadmap = Roadmap(
        nodes=[
            RoadmapNode(id="a", title="第一步", description="做A"),
            RoadmapNode(id="b", title="第二步", description="做B", depends_on=["a"]),
        ]
    )
    store.save_roadmap(session.id, roadmap, reason="initial")
    store.save_roadmap(
        session.id,
        Roadmap(nodes=[RoadmapNode(id="a", title="第一步", status="done")]),
        reason="done",
    )
    history = store.get_roadmap_history(session.id)
    assert len(history) == 2 and history[1]["reason"] == "done"

    agent = store.create_agent(session.id, role="leader")
    store.set_session_leader(session.id, agent.id)
    assert store.get_leader_meta(session.id).id == agent.id
    detail = store.get_agent_detail(session.id, agent.id)
    assert detail.agent.role == "leader"

    q = questions.create_question(
        session.id, question="Proceed?", options=["yes", "no"], leader_id=agent.id
    )
    assert questions.list_questions(session.id, status="pending")[0].id == q.id
    answered = questions.answer_question(session.id, q.id, "yes")
    assert answered.status == "answered" and answered.answer == "yes"
    with pytest.raises(ValueError):
        questions.answer_question(session.id, q.id, "again")

    store.save_final_reply(session.id, "<!DOCTYPE html><html><body>ok</body></html>", agent.id)
    reply = store.get_final_reply(session.id)
    assert reply and reply["is_html"] is True

    workspace_file = store.session_dir(session.id) / "workspace" / "out.txt"
    workspace_file.write_text("hello", encoding="utf-8")
    assert store.resolve_session_file(session.id, "workspace/out.txt") == workspace_file
    artifacts = store.list_artifacts(session.id)
    assert any(item["path"] == "workspace/out.txt" for item in artifacts)
    with pytest.raises(ValueError):
        store.resolve_session_file(session.id, "../meta.json")


def test_model_api_key_encryption(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_SECRET", "test-secret")
    created = model_store.create_model(
        ModelCreate(
            name="Test",
            api_base="https://example.com/v1",
            model="m",
            api_key="sk-secret-1234",
        )
    )
    raw_text = (data_dir() / "settings" / "models.json").read_text(encoding="utf-8")
    raw = json.loads(raw_text)
    assert raw[0]["api_key"].startswith("enc:v1:")
    assert "sk-secret-1234" not in raw_text
    assert created.api_key_set and created.api_key_hint == "...1234"
    assert model_store.get_model(created.id).api_key == "sk-secret-1234"
    model_store.update_model(created.id, ModelUpdate(api_key="sk-new-5678"))
    assert model_store.get_model(created.id).api_key == "sk-new-5678"


def test_file_tools_host_access_toggle(tmp_path, monkeypatch):
    import asyncio
    from tools.builtin import build_default_registry
    from tools.registry import ToolContext

    workspace = data_dir() / "sessions" / "s" / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    external = tmp_path / "outside.txt"
    external.write_text("outside", encoding="utf-8")
    ctx = ToolContext(session_id="s", agent_id="a", workspace=workspace)
    registry = build_default_registry()

    monkeypatch.delenv("RESTRICT_HOST_ACCESS", raising=False)
    out = asyncio.run(registry.execute("read_file", {"path": str(external)}, ctx))
    assert "outside" in out

    monkeypatch.setenv("RESTRICT_HOST_ACCESS", "1")
    out = asyncio.run(registry.execute("read_file", {"path": str(external)}, ctx))
    assert "Error:" in out and "escapes workspace" in out
