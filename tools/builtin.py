from __future__ import annotations

import asyncio
import html
import json
import os
import re
import signal
import uuid
from pathlib import Path
from typing import Any

import httpx

from tools.registry import Tool, ToolContext, ToolRegistry

MAX_OUTPUT_CHARS = 20_000


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def _resolve_path(workspace: Path, raw_path: str) -> Path:
    root = workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = Path(raw_path).expanduser() if raw_path else Path(".")
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = candidate.resolve()
    if not (candidate == root or candidate.is_relative_to(root)):
        from config import host_access_unrestricted

        if not host_access_unrestricted():
            raise ValueError(
                f"path escapes workspace: {raw_path} (workspace is {root})"
            )
    return candidate


def _relative(workspace: Path, path: Path) -> str:
    try:
        rel = path.resolve().relative_to(workspace.resolve())
        return "." if str(rel) == "." else rel.as_posix()
    except ValueError:
        return str(path.resolve())


async def _list_files(args: dict[str, Any], ctx: ToolContext) -> str:
    target = _resolve_path(ctx.workspace, str(args.get("path") or "."))
    if not target.exists():
        return f"Error: path does not exist: {args.get('path')}"
    if not target.is_dir():
        return f"Error: not a directory: {args.get('path')}"
    entries: list[dict[str, Any]] = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.is_dir():
            entries.append({"name": child.name, "type": "dir"})
        else:
            try:
                size = child.stat().st_size
            except OSError:
                size = None
            entries.append({"name": child.name, "type": "file", "size": size})
        if len(entries) >= 500:
            break
    return _truncate(
        json.dumps(
            {"path": _relative(ctx.workspace, target), "entries": entries},
            ensure_ascii=False,
            indent=2,
        )
    )


async def _read_file(args: dict[str, Any], ctx: ToolContext) -> str:
    raw_path = str(args.get("path") or "")
    if not raw_path:
        return "Error: path is required"
    target = _resolve_path(ctx.workspace, raw_path)
    if not target.exists():
        return f"Error: file does not exist: {raw_path}"
    if not target.is_file():
        return f"Error: not a file: {raw_path}"
    data = target.read_bytes()
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    total = len(lines)
    start = max(1, int(args.get("start_line") or 1))
    raw_end = args.get("end_line")
    end = min(total, int(raw_end)) if raw_end is not None else min(total, start + 399)
    if start > total:
        return f"Error: start_line {start} beyond end of file ({total} lines)"
    numbered = [f"{index}: {lines[index - 1]}" for index in range(start, end + 1)]
    header = f"{_relative(ctx.workspace, target)} (lines {start}-{end} of {total})"
    body = "\n".join(numbered)
    if end < total:
        body += f"\n... [{total - end} more lines; use start_line/end_line to read further]"
    return _truncate(f"{header}\n{body}")


async def _write_file(args: dict[str, Any], ctx: ToolContext) -> str:
    raw_path = str(args.get("path") or "")
    content = args.get("content")
    if not raw_path:
        return "Error: path is required"
    if not isinstance(content, str):
        return "Error: content must be a string"
    target = _resolve_path(ctx.workspace, raw_path)
    if target.exists() and target.is_dir():
        return f"Error: path is a directory: {raw_path}"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex[:8]}")
    try:
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return f"Wrote {len(content)} chars to {_relative(ctx.workspace, target)}"


async def _run_shell(args: dict[str, Any], ctx: ToolContext) -> str:
    command = str(args.get("command") or "").strip()
    if not command:
        return "Error: command is required"
    try:
        timeout = float(args.get("timeout_seconds") or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    timeout = max(1.0, min(timeout, 120.0))
    ctx.workspace.mkdir(parents=True, exist_ok=True)

    if ctx.container_name:
        from sub_agent.isolation.docker import exec_in_container_sync

        exit_code, stdout, stderr, timed_out = await asyncio.to_thread(
            exec_in_container_sync, ctx.container_name, command, timeout
        )
        parts = [f"exit_code: {exit_code}"]
        if timed_out:
            parts.append(f"timed_out: after {timeout:g}s")
        parts.append(f"stdout:\n{stdout}" if stdout else "stdout: (empty)")
        parts.append(f"stderr:\n{stderr}" if stderr else "stderr: (empty)")
        return _truncate("\n".join(parts))

    proc = await asyncio.create_subprocess_exec(
        "/bin/bash",
        "-lc",
        command,
        cwd=str(ctx.workspace),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout_b, stderr_b = await proc.communicate()

    stdout = stdout_b.decode("utf-8", errors="replace")
    stderr = stderr_b.decode("utf-8", errors="replace")
    parts = [f"exit_code: {proc.returncode if proc.returncode is not None else 'killed'}"]
    if timed_out:
        parts.append(f"timed_out: after {timeout:g}s")
    parts.append(f"stdout:\n{stdout}" if stdout else "stdout: (empty)")
    parts.append(f"stderr:\n{stderr}" if stderr else "stderr: (empty)")
    return _truncate("\n".join(parts))


def _html_to_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


async def _web_fetch(args: dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return "Error: url must start with http:// or https://"
    try:
        async with httpx.AsyncClient(
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": "PhoenixBrain/0.1"},
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        return f"Error: fetch failed: {exc}"
    content_type = response.headers.get("content-type", "")
    text = response.text
    if "html" in content_type.lower():
        text = _html_to_text(text)
    header = (
        f"URL: {response.url}\nStatus: {response.status_code}\n"
        f"Content-Type: {content_type or 'unknown'}"
    )
    return _truncate(f"{header}\n\n{text}")




async def _http_request(args: dict[str, Any], ctx: ToolContext) -> str:
    method = str(args.get("method") or "GET").upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        return "Error: invalid HTTP method"
    url = str(args.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return "Error: url must start with http:// or https://"
    headers = args.get("headers") if isinstance(args.get("headers"), dict) else {}
    params = args.get("params") if isinstance(args.get("params"), dict) else None
    timeout = float(args.get("timeout_seconds") or 30)
    timeout = max(1.0, min(timeout, 120.0))
    kwargs: dict[str, Any] = {
        "headers": {str(k): str(v) for k, v in headers.items()},
        "params": params,
    }
    if "json" in args and args["json"] is not None:
        kwargs["json"] = args["json"]
    elif "body" in args and args["body"] is not None:
        kwargs["content"] = str(args["body"]).encode("utf-8")
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        return f"Error: request failed: {exc}"
    header_text = "\n".join(f"{k}: {v}" for k, v in response.headers.items())
    body = response.text
    try:
        body = json.dumps(response.json(), ensure_ascii=False, indent=2)
    except ValueError:
        pass
    return _truncate(
        f"Status: {response.status_code}\nHeaders:\n{header_text}\n\n{body}"
    )


async def _ask_leader(args: dict[str, Any], ctx: ToolContext) -> str:
    question = str(args.get("question") or "").strip()
    if not question:
        return "Error: question is required"
    from sessions import mailbox, store as session_store

    try:
        meta = session_store.get_agent_meta(ctx.session_id, ctx.agent_id)
    except FileNotFoundError:
        return "Error: agent metadata not found"
    if not meta.parent_agent_id:
        return "Error: this agent has no parent agent to ask"
    options_raw = args.get("options") or []
    options = (
        [str(item) for item in options_raw if str(item).strip()]
        if isinstance(options_raw, list)
        else []
    )
    mailbox.append_event(
        ctx.session_id,
        meta.parent_agent_id,
        {
            "type": "needs_input",
            "agent_id": ctx.agent_id,
            "node_id": meta.node_id,
            "question": question,
            "context": str(args.get("context") or "").strip(),
            "options": options,
        },
    )
    session_store.set_agent_status(ctx.session_id, ctx.agent_id, "waiting_input")
    return _json(
        {
            "ok": True,
            "note": "Question sent to the Task Leader. End your turn; you will be resumed with the answer.",
        }
    )


async def _load_skill(args: dict[str, Any], ctx: ToolContext) -> str:
    name = str(args.get("name") or "").strip()
    if not name:
        return "Error: name is required"
    from skills import loader

    try:
        return loader.load_skill(name, args.get("path") or None)
    except (FileNotFoundError, ValueError) as exc:
        return f"Error: {exc}"


async def _notify_leader(args: dict[str, Any], ctx: ToolContext) -> str:
    message = str(args.get("message") or "").strip()
    if not message:
        return "Error: message is required"
    from sessions import mailbox, store as session_store

    try:
        meta = session_store.get_agent_meta(ctx.session_id, ctx.agent_id)
    except FileNotFoundError:
        return "Error: agent metadata not found"
    if not meta.parent_agent_id:
        return "Error: this agent has no parent agent to notify"
    mailbox.append_event(
        ctx.session_id,
        meta.parent_agent_id,
        {
            "type": "progress",
            "agent_id": ctx.agent_id,
            "node_id": meta.node_id,
            "message": message,
        },
    )
    return _json({"ok": True})


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()

    registry.register(
        Tool(
            name="list_files",
            description="List files and directories inside the agent workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Directory relative to workspace. Defaults to '.'.",
                    }
                },
            },
            handler=_list_files,
        )
    )
    registry.register(
        Tool(
            name="read_file",
            description=(
                "Read a UTF-8 text file inside the workspace with line numbers. "
                "Use start_line/end_line for large files."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path in workspace."},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                "required": ["path"],
            },
            handler=_read_file,
        )
    )
    registry.register(
        Tool(
            name="write_file",
            description=(
                "Create or overwrite a UTF-8 text file inside the workspace. "
                "Parent directories are created automatically."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path in workspace."},
                    "content": {"type": "string", "description": "Full file content."},
                },
                "required": ["path", "content"],
            },
            handler=_write_file,
        )
    )
    registry.register(
        Tool(
            name="run_shell",
            description=(
                "Run a bash command on the server with the workspace as the working "
                "directory. Returns exit code, stdout and stderr."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command to run."},
                    "timeout_seconds": {
                        "type": "number",
                        "description": "Timeout in seconds (1-120). Default 30.",
                    },
                },
                "required": ["command"],
            },
            handler=_run_shell,
        )
    )
    registry.register(
        Tool(
            name="ask_leader",
            description=(
                "Ask the Task Leader a question when blocked or needing a decision. "
                "Your turn ends and resumes when the Leader answers."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "context": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["question"],
            },
            handler=_ask_leader,
        )
    )
    registry.register(
        Tool(
            name="notify_leader",
            description="Send a short progress update to the Task Leader without pausing.",
            parameters={
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
            },
            handler=_notify_leader,
        )
    )
    registry.register(
        Tool(
            name="http_request",
            description=(
                "Make an HTTP request (GET/POST/PUT/PATCH/DELETE) to an API endpoint "
                "and return status, headers and body. Useful for cross-app actions."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "url": {"type": "string"},
                    "headers": {"type": "object"},
                    "params": {"type": "object"},
                    "json": {},
                    "body": {"type": "string"},
                    "timeout_seconds": {"type": "number"},
                },
                "required": ["url"],
            },
            handler=_http_request,
        )
    )
    registry.register(
        Tool(
            name="load_skill",
            description=(
                "Load a skill's SKILL.md instructions, or a script/resource file via path."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {
                        "type": "string",
                        "description": "Optional relative path inside the skill directory.",
                    },
                },
                "required": ["name"],
            },
            handler=_load_skill,
        )
    )
    registry.register(
        Tool(
            name="web_fetch",
            description="Fetch a web page or HTTP resource and return its text content.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "http(s) URL to fetch."}
                },
                "required": ["url"],
            },
            handler=_web_fetch,
        )
    )
    from tools.browser import browser_tools

    for tool in browser_tools():
        registry.register(tool)
    return registry
