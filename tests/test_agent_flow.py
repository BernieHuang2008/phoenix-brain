from __future__ import annotations

import asyncio
import json
import time

import pytest

from ai import store as model_store
from ai.models import ModelCreate
from config import data_dir
from sessions import questions, store
from sub_agent.isolation import docker as docker_ops
from sub_agent.isolation import service as isolation_service
from sub_agent.runtime import loop, runner
import dispatch.service as dispatch_service


def _dummy_container(session_id: str, agent_id: str):
    workspace = store.session_dir(session_id) / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spec = isolation_service.resolve_agent_spec(store.get_agent_meta(session_id, agent_id))
    spec.container_name = f"phoenix_brain_agent_{agent_id}"
    return docker_ops.ContainerInfo(
        id="dummy",
        name=spec.container_name,
        image=spec.image,
        status="running",
        created=True,
    )


@pytest.fixture
def mock_container(monkeypatch):
    monkeypatch.setattr(
        isolation_service, "ensure_agent_container", _dummy_container
    )
    monkeypatch.setattr(isolation_service, "cleanup_agent_container", lambda *a, **k: False)


def _tool_call(call_id, name, args):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


def test_leader_spawns_subagent_and_saves_html_reply(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    state = {"leader": 0, "sub": 0}

    async def fake_dispatch(config, messages, **kwargs):
        return {
            "role": "assistant",
            "content": json.dumps(
                {"kind": "task", "title": "写文件", "goal": "创建 hello.txt"}
            ),
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    async def fake_chat(config, messages, *, tools=None, **kwargs):
        system = messages[0]["content"]
        if "the Task Leader for session" in system:
            state["leader"] += 1
            n = state["leader"]
            if n == 1:
                return {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "",
                    "tool_calls": [
                        _tool_call(
                            "l1",
                            "propose_roadmap",
                            {
                                "reason": "plan",
                                "nodes": [
                                    {
                                        "id": "n1",
                                        "title": "写文件",
                                        "description": "创建 hello.txt",
                                        "depends_on": [],
                                    }
                                ],
                            },
                        )
                    ],
                }
            if n == 2:
                return {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "",
                    "tool_calls": [
                        _tool_call(
                            "l2",
                            "spawn_subagent",
                            {"node_id": "n1", "task": "Create hello.txt", "max_rounds": 25},
                        )
                    ],
                }
            if n == 3:
                return {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "",
                    "tool_calls": [
                        _tool_call("l3", "wait_for_events", {"timeout_seconds": 10})
                    ],
                }
            if n == 4:
                return {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "",
                    "tool_calls": [
                        _tool_call(
                            "l4",
                            "revise_roadmap",
                            {
                                "reason": "verified",
                                "operations": [
                                    {"op": "update", "node_id": "n1", "status": "done"}
                                ],
                            },
                        )
                    ],
                }
            return {
                "role": "assistant",
                "content": "<!DOCTYPE html><html><body><h1>Done</h1></body></html>",
                "reasoning_content": "",
                "tool_calls": None,
            }
        state["sub"] += 1
        if state["sub"] == 1:
            return {
                "role": "assistant",
                "content": "",
                "reasoning_content": "",
                "tool_calls": [
                    _tool_call(
                        "s1",
                        "write_file",
                        {"path": "hello.txt", "content": "hi"},
                    )
                ],
            }
        return {
            "role": "assistant",
            "content": "sub done",
            "reasoning_content": "",
            "tool_calls": None,
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)
    monkeypatch.setattr(dispatch_service, "chat_completion_message", fake_dispatch)

    async def main():
        result = await dispatch_service.dispatch_message("请创建 hello.txt")
        session_id = result["session"]["id"]
        leader_id = result["leader"]["id"]
        await runner.wait_for_agent(session_id, leader_id)
        return session_id, leader_id

    session_id, leader_id = asyncio.run(main())
    detail = store.get_session_detail(session_id)
    assert detail.session.status == "done"
    node = detail.roadmap.nodes[0]
    assert node.status == "done" and len(node.agent_ids) == 1
    sub_id = node.agent_ids[0]
    sub_meta = store.get_agent_meta(session_id, sub_id)
    assert sub_meta.parent_agent_id == leader_id and sub_meta.node_id == "n1"
    assert (
        data_dir() / "sessions" / session_id / "workspace" / "hello.txt"
    ).read_text() == "hi"
    reply = store.get_final_reply(session_id)
    assert reply and reply["is_html"] is True
    assert len(store.get_roadmap_history(session_id)) >= 3


def test_human_question_flow(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Question flow", goal="ask")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    state = {"n": 0}

    async def fake_chat(config, messages, *, tools=None, **kwargs):
        state["n"] += 1
        if state["n"] == 1:
            return {
                "role": "assistant",
                "content": "",
                "reasoning_content": "",
                "tool_calls": [
                    _tool_call(
                        "h1",
                        "ask_human",
                        {
                            "question": "Rollback?",
                            "options": ["yes", "no"],
                            "blocking": True,
                        },
                    )
                ],
            }
        return {
            "role": "assistant",
            "content": "Handled answer",
            "reasoning_content": "",
            "tool_calls": None,
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    async def first_turn():
        runner.submit_user_message(session.id, leader.id, "start")
        await runner.wait_for_agent(session.id, leader.id)

    asyncio.run(first_turn())
    assert store.get_agent_meta(session.id, leader.id).status == "waiting_human"
    assert store.get_session(session.id).status == "waiting_human"
    pending = questions.list_questions(session.id, status="pending")
    assert len(pending) == 1
    q = questions.answer_question(session.id, pending[0].id, "yes")

    async def resume():
        runner.submit_user_message(
            session.id,
            leader.id,
            f"Human answered question {q.id}.\nQuestion: {q.question}\nAnswer: {q.answer}",
            model_id=leader.model_id,
        )
        await runner.wait_for_agent(session.id, leader.id)

    asyncio.run(resume())
    assert store.get_agent_meta(session.id, leader.id).status == "done"
    assert store.get_session(session.id).status == "done"


def test_cancel_agent(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Cancel flow", goal="cancel")
    agent = store.create_agent(session.id, model_id=model.id)

    async def slow_chat(config, messages, **kwargs):
        await asyncio.sleep(5)
        return {
            "role": "assistant",
            "content": "late",
            "reasoning_content": "",
            "tool_calls": None,
        }

    monkeypatch.setattr(loop, "chat_completion_message", slow_chat)

    async def main():
        runner.submit_user_message(session.id, agent.id, "go")
        await asyncio.sleep(0.2)
        await runner.cancel_agent(session.id, agent.id)

    asyncio.run(main())
    assert store.get_agent_meta(session.id, agent.id).status == "cancelled"


def test_http_request_tool():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            data = json.loads(self.rfile.read(length))
            body = json.dumps({"echo": data, "ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        from tools.builtin import build_default_registry
        from tools.registry import ToolContext

        ctx = ToolContext(session_id="s", agent_id="a", workspace=data_dir() / "tmp")
        out = asyncio.run(
            build_default_registry().execute(
                "http_request",
                {
                    "method": "POST",
                    "url": f"http://127.0.0.1:{port}/x",
                    "json": {"a": 1},
                },
                ctx,
            )
        )
        assert '"ok": true' in out and '"a": 1' in out
    finally:
        server.shutdown()


def test_agent_timeout(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Timeout flow", goal="timeout")
    agent = store.create_agent(session.id, model_id=model.id)

    async def slow_chat(config, messages, **kwargs):
        await asyncio.sleep(5)
        return {
            "role": "assistant",
            "content": "late",
            "reasoning_content": "",
            "tool_calls": None,
        }

    monkeypatch.setattr(loop, "chat_completion_message", slow_chat)
    monkeypatch.setattr(runner, "agent_timeout_seconds", lambda: 0.4)

    async def main():
        runner.submit_user_message(session.id, agent.id, "go")
        await runner.wait_for_agent(session.id, agent.id)

    asyncio.run(main())
    detail = store.get_agent_detail(session.id, agent.id)
    assert detail.agent.status == "failed"
    assert any(entry.type == "timeout" for entry in detail.transcript)


def test_repair_dangling_tool_call_after_interruption(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Repair flow", goal="resume")
    agent = store.create_agent(session.id, model_id=model.id)
    messages_path = store.agent_dir(session.id, agent.id) / "messages.json"
    messages_path.write_text(
        json.dumps(
            [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "start"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_wait",
                            "type": "function",
                            "function": {
                                "name": "wait_for_events",
                                "arguments": '{"timeout_seconds": 120}',
                            },
                        }
                    ],
                },
                {"role": "user", "content": "继续工作"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    seen_roles: list[str] = []

    async def fake_chat(config, messages, **kwargs):
        # Validate the repaired history: tool result must immediately follow the
        # assistant tool_calls message, before the user message.
        for i, message in enumerate(messages):
            if message.get("role") == "assistant" and message.get("tool_calls"):
                expected = [str(call["id"]) for call in message["tool_calls"]]
                found = []
                j = i + 1
                while j < len(messages) and messages[j].get("role") == "tool":
                    found.append(str(messages[j].get("tool_call_id")))
                    j += 1
                assert found == expected
        seen_roles.extend(str(m.get("role")) for m in messages)
        return {
            "role": "assistant",
            "content": "recovered",
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    async def main():
        runner.submit_user_message(session.id, agent.id, "继续工作")
        await runner.wait_for_agent(session.id, agent.id)

    asyncio.run(main())
    detail = store.get_agent_detail(session.id, agent.id)
    assert detail.agent.status == "done"
    assert any(entry.type == "warning" for entry in detail.transcript)
    saved = json.loads(messages_path.read_text(encoding="utf-8"))
    assert any(
        m.get("role") == "tool" and m.get("tool_call_id") == "call_wait" for m in saved
    )


def test_spawn_requires_explicit_max_rounds(mock_container, monkeypatch):
    from tools.leader import build_leader_registry
    from tools.registry import ToolContext

    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Spawn rounds", goal="test")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    ctx = ToolContext(
        session_id=session.id,
        agent_id=leader.id,
        workspace=store.session_dir(session.id) / "workspace",
    )
    registry = build_leader_registry()

    async def fake_chat(config, messages, **kwargs):
        return {
            "role": "assistant",
            "content": "done",
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    async def main():
        missing = await registry.execute(
            "spawn_subagent", {"task": "do something"}, ctx
        )
        assert "max_rounds is required" in missing
        ok = await registry.execute(
            "spawn_subagent",
            {"task": "do something", "max_rounds": 25},
            ctx,
        )
        assert '"ok": true' in ok and '"max_rounds": 25' in ok
        sub = next(
            a for a in store.list_agents(session.id) if a.role == "subagent"
        )
        assert store.get_agent_meta(session.id, sub.id).max_rounds == 25
        await runner.wait_for_agent(session.id, sub.id)

    asyncio.run(main())


def test_subagent_max_rounds_exit_and_restart(mock_container, monkeypatch):
    from tools.leader import build_leader_registry
    from tools.registry import ToolContext

    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Max rounds restart", goal="test")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    sub = store.create_agent(
        session.id,
        role="subagent",
        model_id=model.id,
        parent_agent_id=leader.id,
        max_rounds=1,
    )
    calls = {"n": 0}

    async def fake_chat(config, messages, **kwargs):
        joined = "\n".join(str(m.get("content", "")) for m in messages)
        if "Continue after restart" in joined:
            return {
                "role": "assistant",
                "content": "finished after restart",
                "reasoning_content": "",
                "tool_calls": None,
                "usage": {},
            }
        calls["n"] += 1
        return {
            "role": "assistant",
            "content": "",
            "reasoning_content": "",
            "tool_calls": [
                _tool_call(
                    "loop",
                    "write_file",
                    {"path": f"f{calls['n']}.txt", "content": "x"},
                )
            ],
            "usage": {},
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    async def main():
        runner.submit_user_message(session.id, sub.id, "start")
        await runner.wait_for_agent(session.id, sub.id)

    asyncio.run(main())
    meta = store.get_agent_meta(session.id, sub.id)
    assert meta.status == "max_rounds"
    detail = store.get_agent_detail(session.id, sub.id)
    assert any(entry.type == "max_rounds" for entry in detail.transcript)
    assert calls["n"] == 1

    ctx = ToolContext(
        session_id=session.id,
        agent_id=leader.id,
        workspace=store.session_dir(session.id) / "workspace",
    )
    registry = build_leader_registry()
    assert "restart_subagent" in registry.names()

    async def restart():
        out = await registry.execute(
            "restart_subagent",
            {
                "agent_id": sub.id,
                "max_rounds": 3,
                "message": "Continue after restart",
            },
            ctx,
        )
        assert '"ok": true' in out, out
        await runner.wait_for_agent(session.id, sub.id)

    asyncio.run(restart())
    meta = store.get_agent_meta(session.id, sub.id)
    assert meta.max_rounds == 3
    assert meta.status == "done"
    assert store.get_agent_detail(session.id, sub.id).agent.status == "done"


def test_leader_has_no_max_step_limit(mock_container, monkeypatch):
    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Leader unlimited", goal="test")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    state = {"n": 0}

    async def fake_chat(config, messages, **kwargs):
        state["n"] += 1
        if state["n"] <= 42:
            return {
                "role": "assistant",
                "content": "",
                "reasoning_content": "",
                "tool_calls": [_tool_call(f"c{state['n']}", "get_session_state", {})],
                "usage": {},
            }
        return {
            "role": "assistant",
            "content": "leader done",
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    async def main():
        runner.submit_user_message(session.id, leader.id, "go")
        await runner.wait_for_agent(session.id, leader.id)

    asyncio.run(main())
    assert store.get_agent_meta(session.id, leader.id).status == "done"
    assert state["n"] == 43


def test_whole_host_mount_requires_human_approval(mock_container, monkeypatch):
    from sessions import permissions, questions
    from tools.builtin import build_default_registry
    from tools.leader import build_leader_registry
    from tools.registry import ToolContext

    model = model_store.create_model(
        ModelCreate(name="Mock", api_base="http://127.0.0.1:9/v1", model="mock")
    )
    session = store.create_session(title="Host mount policy", goal="test")
    leader = store.create_agent(session.id, role="leader", model_id=model.id)
    store.set_session_leader(session.id, leader.id)
    ctx = ToolContext(
        session_id=session.id,
        agent_id=leader.id,
        workspace=store.session_dir(session.id) / "workspace",
    )
    registry = build_leader_registry()
    assert "request_host_mount_access" in registry.names()
    assert "request_host_mount_access" not in build_default_registry().names()

    async def fake_chat(config, messages, **kwargs):
        return {
            "role": "assistant",
            "content": "done",
            "reasoning_content": "",
            "tool_calls": None,
            "usage": {},
        }

    monkeypatch.setattr(loop, "chat_completion_message", fake_chat)

    ro_mount = [{"host": "/", "container": "/host", "mode": "ro"}]
    rw_mount = [{"host": "/", "container": "/host", "mode": "rw"}]

    async def main():
        # ro whole-host mount is blocked until human approval
        out = await registry.execute(
            "spawn_subagent",
            {
                "node_id": None,
                "task": "inspect host",
                "max_rounds": 25,
                "mounts": ro_mount,
                "mount_reason": "read config files",
            },
            ctx,
        )
        assert "requires_human_approval" in out
        assert not any(
            a.role == "subagent" for a in store.list_agents(session.id)
        )
        pending = questions.list_questions(session.id, status="pending")
        assert len(pending) == 1
        q = pending[0]
        assert q.kind == "host_mount_request"
        assert q.meta["requested_mode"] == "ro"
        assert store.get_agent_meta(session.id, leader.id).status == "waiting_human"

        # deny first: still blocked
        denied = questions.answer_question(session.id, q.id, "拒绝")
        assert permissions.apply_host_mount_answer(session.id, denied, denied.answer) is None
        assert store.get_host_mount_grant(session.id) is None

        # retry -> a new approval question is created; approve read-only
        out = await registry.execute(
            "spawn_subagent",
            {
                "node_id": None,
                "task": "inspect host",
                "max_rounds": 25,
                "mounts": ro_mount,
                "mount_reason": "read config files",
            },
            ctx,
        )
        assert "requires_human_approval" in out
        pending = questions.list_questions(session.id, status="pending")
        q2 = pending[-1]
        answered = questions.answer_question(session.id, q2.id, "允许只读挂载")
        assert permissions.apply_host_mount_answer(session.id, answered, answered.answer) == "ro"
        assert store.get_host_mount_grant(session.id)["mode"] == "ro"
        store.set_agent_status(session.id, leader.id, "working")

        # ro now succeeds
        out = await registry.execute(
            "spawn_subagent",
            {
                "node_id": None,
                "task": "inspect host",
                "max_rounds": 25,
                "mounts": ro_mount,
                "mount_reason": "read config files",
            },
            ctx,
        )
        assert '"ok": true' in out, out
        sub = next(
            a for a in store.list_agents(session.id) if a.role == "subagent"
        )
        await runner.wait_for_agent(session.id, sub.id)

        # rw still requires a separate human approval
        out = await registry.execute(
            "spawn_subagent",
            {
                "node_id": None,
                "task": "modify host",
                "max_rounds": 25,
                "mounts": rw_mount,
                "mount_reason": "write config files",
            },
            ctx,
        )
        assert "requires_human_approval" in out
        pending = questions.list_questions(session.id, status="pending")
        assert len(pending) == 1 and pending[0].meta["requested_mode"] == "rw"
        answered_rw = questions.answer_question(
            session.id, pending[0].id, "允许读写挂载"
        )
        assert permissions.apply_host_mount_answer(
            session.id, answered_rw, answered_rw.answer
        ) == "rw"
        assert store.get_host_mount_grant(session.id)["mode"] == "rw"
        store.set_agent_status(session.id, leader.id, "working")
        out = await registry.execute(
            "spawn_subagent",
            {
                "node_id": None,
                "task": "modify host",
                "max_rounds": 25,
                "mounts": rw_mount,
                "mount_reason": "write config files",
            },
            ctx,
        )
        assert '"ok": true' in out, out
        subs = [a for a in store.list_agents(session.id) if a.role == "subagent"]
        await runner.wait_for_agent(session.id, subs[-1].id)

    asyncio.run(main())
    transcript = [
        json.loads(line)
        for line in (store.session_dir(session.id) / "transcript.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    types = [item["type"] for item in transcript]
    assert "host_mount_granted" in types
    assert "host_mount_used" in types
