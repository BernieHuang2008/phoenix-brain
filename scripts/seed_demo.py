from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sessions import store
from sessions.models import Roadmap, RoadmapNode  # noqa: E402


def _iso(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


def seed() -> None:
    existing = {s.title for s in store.list_sessions()}
    if "排查蓝牙耳机断连" in existing:
        print("demo data already present; skipping")
        return

    created = _iso(-timedelta(hours=2))
    session = store.create_session(
        title="排查蓝牙耳机断连",
        goal="找出蓝牙耳机频繁断连的原因并给出修复方案",
        project="phoenix_brain",
        tags=["bluetooth", "ubuntu"],
        created_at=created,
    )

    expert_done = store.create_agent(
        session.id,
        expert_name="bluetooth",
        agent_id="c4d5e6f7-0000-4000-8000-000000000003",
        status="done",
        created_at=_iso(-timedelta(hours=2)),
        role="expert",
    )
    expert_work = store.create_agent(
        session.id,
        expert_name="bluetooth",
        agent_id="a1b2c3d4-0000-4000-8000-000000000001",
        status="working",
        created_at=_iso(-timedelta(hours=1)),
        role="expert",
    )
    plain_work = store.create_agent(
        session.id,
        agent_id="abc256de-0000-4000-8000-000000000002",
        status="working",
        created_at=_iso(-timedelta(minutes=40)),
    )
    failed_agent = store.create_agent(
        session.id,
        expert_name="bluetooth",
        agent_id="f9e8d7c6-0000-4000-8000-000000000004",
        status="failed",
        created_at=_iso(-timedelta(minutes=30)),
        role="expert",
    )

    store.append_agent_transcript(
        session.id,
        expert_done.id,
        {
            "type": "thinking",
            "content": "先确认适配器状态和最近的 kernel 日志。",
            "timestamp": _iso(-timedelta(hours=1, minutes=55)),
        },
    )
    store.append_agent_transcript(
        session.id,
        expert_done.id,
        {
            "type": "tool_call",
            "content": "bluetoothctl info",
            "tool": "shell",
            "args": {"cmd": "bluetoothctl info"},
            "timestamp": _iso(-timedelta(hours=1, minutes=50)),
        },
    )
    store.append_agent_transcript(
        session.id,
        expert_done.id,
        {
            "type": "tool_result",
            "content": "Device 7C:2E:0D:11:22:33\n\tName: WH-1000XM5\n\tConnected: yes",
            "tool": "shell",
            "timestamp": _iso(-timedelta(hours=1, minutes=49)),
        },
    )
    store.append_agent_transcript(
        session.id,
        expert_done.id,
        {
            "type": "assistant_message",
            "content": "已收集适配器、设备与 dmesg 日志，设备当前处于连接状态。",
            "timestamp": _iso(-timedelta(hours=1, minutes=45)),
        },
    )
    store.append_agent_transcript(
        session.id,
        expert_work.id,
        {
            "type": "thinking",
            "content": "断连间隔约 15 分钟，怀疑电源管理或固件问题。",
            "timestamp": _iso(-timedelta(minutes=35)),
        },
    )
    store.append_agent_transcript(
        session.id,
        plain_work.id,
        {
            "type": "tool_call",
            "content": "检查 powertop 日志",
            "tool": "shell",
            "args": {"cmd": "journalctl -k | grep -i bluetooth | tail -50"},
            "timestamp": _iso(-timedelta(minutes=20)),
        },
    )

    roadmap = Roadmap(
        nodes=[
            RoadmapNode(
                id="collect",
                title="收集日志",
                description="读取系统日志与蓝牙状态",
                status="done",
                agent_ids=[expert_done.id],
            ),
            RoadmapNode(
                id="diagnose",
                title="定位原因",
                description="对比断连日志与驱动版本",
                status="working",
                depends_on=["collect"],
                agent_ids=[expert_work.id, plain_work.id],
            ),
            RoadmapNode(
                id="fix",
                title="修复验证",
                description="调整配置并重连测试",
                status="pending",
                depends_on=["diagnose"],
            ),
            RoadmapNode(
                id="reinstall",
                title="重装驱动",
                description="尝试重装 bluez 与固件",
                status="failed",
                depends_on=["diagnose"],
                agent_ids=[failed_agent.id],
            ),
            RoadmapNode(
                id="rollback",
                title="回滚方案",
                description="恢复原配置并观察",
                status="pending",
                depends_on=["diagnose"],
            ),
        ]
    )
    store.save_roadmap(session.id, roadmap)

    old = store.create_session(
        title="整理服务器备份方案",
        goal="对比 rsync 与 restic 的备份策略",
        created_at=_iso(-timedelta(days=140)),
    )
    old_meta = store.get_session(old.id)
    old_meta.status = "done"
    store.save_session_meta(old_meta)

    print(f"seeded session {session.id}")


if __name__ == "__main__":
    seed()
