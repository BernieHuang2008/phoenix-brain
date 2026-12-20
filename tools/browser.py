from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from websockets.asyncio.client import connect as ws_connect

from tools.registry import Tool, ToolContext

MAX_TEXT = 8000
MAX_LINKS = 40

_sessions: dict[tuple[str, str], dict[str, Any]] = {}
_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _lock_for(key: tuple[str, str]) -> asyncio.Lock:
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


def _find_browser() -> str | None:
    executable = os.getenv("BROWSER_EXECUTABLE", "").strip()
    if executable:
        return executable
    for candidate in (
        "chromium",
        "chromium-browser",
        "google-chrome",
        "google-chrome-stable",
        "chrome",
    ):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


SNAPSHOT_JS = """() => {
    const text = (document.body && document.body.innerText) ? document.body.innerText : '';
    const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 60).map(a => ({
        href: a.href,
        text: (a.innerText || a.textContent || '').trim().slice(0, 120)
    }));
    return { title: document.title || '', url: location.href, text, links };
}"""


async def _start_session(ctx: ToolContext) -> dict[str, Any]:
    executable = _find_browser()
    if not executable:
        raise RuntimeError(
            "no chromium/chrome executable found; install chromium or set BROWSER_EXECUTABLE"
        )
    port = _free_port()
    profile_dir = tempfile.mkdtemp(prefix="phoenix_browser_")
    proc = subprocess.Popen(
        [
            executable,
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--no-first-run",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    version_url = f"http://127.0.0.1:{port}/json/version"
    ready = False
    async with httpx.AsyncClient(timeout=2) as client:
        for _ in range(80):
            try:
                response = await client.get(version_url)
                if response.status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.15)
        if not ready:
            proc.terminate()
            shutil.rmtree(profile_dir, ignore_errors=True)
            raise RuntimeError("chromium devtools endpoint did not start")
        target_response = await client.put(
            f"http://127.0.0.1:{port}/json/new?about:blank", timeout=10
        )
        target_response.raise_for_status()
        target = target_response.json()
    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        proc.terminate()
        shutil.rmtree(profile_dir, ignore_errors=True)
        raise RuntimeError("could not open a browser target")
    ws = await ws_connect(ws_url, max_size=None)
    session = {
        "proc": proc,
        "ws": ws,
        "port": port,
        "profile_dir": profile_dir,
        "counter": 0,
        "session_id": ctx.session_id,
        "agent_id": ctx.agent_id,
    }
    _sessions[(ctx.session_id, ctx.agent_id)] = session
    await _cdp(session, "Page.enable")
    await _cdp(session, "Runtime.enable")
    return session


async def _cdp(
    session: dict[str, Any], method: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    session["counter"] += 1
    command_id = session["counter"]
    await session["ws"].send(
        json.dumps({"id": command_id, "method": method, "params": params or {}})
    )
    while True:
        raw = await asyncio.wait_for(session["ws"].recv(), timeout=30)
        message = json.loads(raw)
        if message.get("id") == command_id:
            if "error" in message:
                raise RuntimeError(f"CDP {method} error: {message['error']}")
            return message.get("result", {})


async def _eval(session: dict[str, Any], expression: str) -> Any:
    result = await _cdp(
        session,
        "Runtime.evaluate",
        {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        },
    )
    if "exceptionDetails" in result:
        raise RuntimeError(f"page script error: {result['exceptionDetails']}")
    return result.get("result", {}).get("value")


async def _ensure_session(ctx: ToolContext) -> dict[str, Any]:
    key = (ctx.session_id, ctx.agent_id)
    session = _sessions.get(key)
    if session is not None:
        proc = session.get("proc")
        if proc is not None and proc.poll() is None:
            return session
        await close_browser(ctx.session_id, ctx.agent_id)
    return await _start_session(ctx)


async def _wait_ready(session: dict[str, Any], timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            state = await _eval(session, "document.readyState")
            if state in ("interactive", "complete"):
                return
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.15)


def _format_snapshot(data: dict[str, Any]) -> str:
    text = " ".join(str(data.get("text") or "").split())[:MAX_TEXT]
    links = data.get("links") or []
    lines = [
        f"URL: {data.get('url', '')}",
        f"Title: {data.get('title', '')}",
        f"Text: {text}",
    ]
    if links:
        lines.append("Links:")
        for index, link in enumerate(links[:MAX_LINKS], start=1):
            lines.append(f"{index}. [{link.get('text', '')}]({link.get('href', '')})")
    return "\n".join(lines)


async def _snapshot(session: dict[str, Any]) -> str:
    data = await _eval(session, f"({SNAPSHOT_JS})()")
    return _format_snapshot(data if isinstance(data, dict) else {})


async def _browser_open(args: dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    if not (
        url.startswith("http://")
        or url.startswith("https://")
        or url.startswith("data:")
    ):
        return "Error: url must start with http://, https:// or data:"
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        try:
            session = await _ensure_session(ctx)
            await _cdp(session, "Page.navigate", {"url": url})
            await _wait_ready(session)
            await asyncio.sleep(0.3)
            return await _snapshot(session)
        except Exception as exc:  # noqa: BLE001
            return f"Error: browser_open failed: {exc}"


async def _browser_snapshot(args: dict[str, Any], ctx: ToolContext) -> str:
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        session = _sessions.get(key)
        if not session:
            return "Error: no open browser page; call browser_open first"
        try:
            return await _snapshot(session)
        except Exception as exc:  # noqa: BLE001
            return f"Error: snapshot failed: {exc}"


async def _browser_click(args: dict[str, Any], ctx: ToolContext) -> str:
    selector = str(args.get("selector") or "").strip()
    if not selector:
        return "Error: selector is required"
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        session = _sessions.get(key)
        if not session:
            return "Error: no open browser page; call browser_open first"
        try:
            script = """((selector) => {
                const el = document.querySelector(selector);
                if (!el) return {ok: false, error: 'element not found'};
                el.scrollIntoView({block: 'center'});
                el.click();
                return {ok: true};
            })(%s)""" % json.dumps(selector)
            result = await _eval(session, script)
            if isinstance(result, dict) and not result.get("ok"):
                return f"Error: click failed: {result.get('error')}"
            await asyncio.sleep(0.5)
            await _wait_ready(session, timeout=8)
            return await _snapshot(session)
        except Exception as exc:  # noqa: BLE001
            return f"Error: click failed: {exc}"


async def _browser_fill(args: dict[str, Any], ctx: ToolContext) -> str:
    selector = str(args.get("selector") or "").strip()
    text = str(args.get("text") or "")
    submit = bool(args.get("submit"))
    if not selector:
        return "Error: selector is required"
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        session = _sessions.get(key)
        if not session:
            return "Error: no open browser page; call browser_open first"
        try:
            script = """((selector, text, submit) => {
                const el = document.querySelector(selector);
                if (!el) return {ok: false, error: 'element not found'};
                el.focus();
                const proto = el instanceof HTMLTextAreaElement
                    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                if (setter) setter.call(el, text); else el.value = text;
                el.dispatchEvent(new Event('input', {bubbles: true}));
                el.dispatchEvent(new Event('change', {bubbles: true}));
                if (submit) {
                    const form = el.closest('form');
                    if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
                    else el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
                }
                return {ok: true};
            })(%s, %s, %s)""" % (
                json.dumps(selector),
                json.dumps(text),
                "true" if submit else "false",
            )
            result = await _eval(session, script)
            if isinstance(result, dict) and not result.get("ok"):
                return f"Error: fill failed: {result.get('error')}"
            if submit:
                await asyncio.sleep(0.8)
                await _wait_ready(session, timeout=8)
            return await _snapshot(session)
        except Exception as exc:  # noqa: BLE001
            return f"Error: fill failed: {exc}"


async def _browser_press(args: dict[str, Any], ctx: ToolContext) -> str:
    key_text = str(args.get("key") or "").strip()
    if not key_text:
        return "Error: key is required"
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        session = _sessions.get(key)
        if not session:
            return "Error: no open browser page; call browser_open first"
        try:
            script = """((key) => {
                const el = document.activeElement || document.body;
                el.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true}));
                el.dispatchEvent(new KeyboardEvent('keyup', {key, bubbles: true}));
                return {ok: true};
            })(%s)""" % json.dumps(key_text)
            await _eval(session, script)
            await asyncio.sleep(0.5)
            return await _snapshot(session)
        except Exception as exc:  # noqa: BLE001
            return f"Error: press failed: {exc}"


async def _browser_screenshot(args: dict[str, Any], ctx: ToolContext) -> str:
    key = (ctx.session_id, ctx.agent_id)
    async with _lock_for(key):
        session = _sessions.get(key)
        if not session:
            return "Error: no open browser page; call browser_open first"
        rel = str(args.get("path") or f"artifacts/browser-{int(time.time())}.png")
        root = ctx.workspace.resolve()
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            return "Error: screenshot path escapes workspace"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            params: dict[str, Any] = {"format": "png"}
            if args.get("full_page"):
                metrics = await _cdp(session, "Page.getLayoutMetrics")
                content = metrics.get("contentSize") or {}
                width = max(1, int(content.get("width", 1280)))
                height = max(1, int(content.get("height", 900)))
                params["clip"] = {
                    "x": 0,
                    "y": 0,
                    "width": width,
                    "height": height,
                    "scale": 1,
                }
                params["captureBeyondViewport"] = True
            result = await _cdp(session, "Page.captureScreenshot", params)
            data = base64.b64decode(result.get("data", ""))
            target.write_bytes(data)
            return f"Screenshot saved to {target.relative_to(root).as_posix()}"
        except Exception as exc:  # noqa: BLE001
            return f"Error: screenshot failed: {exc}"


async def _browser_close(args: dict[str, Any], ctx: ToolContext) -> str:
    await close_browser(ctx.session_id, ctx.agent_id)
    return "Browser closed."


async def close_browser(session_id: str, agent_id: str) -> None:
    session = _sessions.pop((session_id, agent_id), None)
    if not session:
        return
    ws = session.get("ws")
    if ws is not None:
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass
    proc = session.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    profile = session.get("profile_dir")
    if profile:
        shutil.rmtree(profile, ignore_errors=True)


def browser_tools() -> list[Tool]:
    return [
        Tool(
            name="browser_open",
            description="Open a URL in a headless Chromium browser and return page title, text and links.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            handler=_browser_open,
        ),
        Tool(
            name="browser_snapshot",
            description="Return the current page URL, title, visible text and links.",
            parameters={"type": "object", "properties": {}},
            handler=_browser_snapshot,
        ),
        Tool(
            name="browser_click",
            description="Click a CSS selector on the current page and return the updated snapshot.",
            parameters={
                "type": "object",
                "properties": {"selector": {"type": "string"}},
                "required": ["selector"],
            },
            handler=_browser_click,
        ),
        Tool(
            name="browser_fill",
            description="Fill an input/textarea by CSS selector; optionally submit its form.",
            parameters={
                "type": "object",
                "properties": {
                    "selector": {"type": "string"},
                    "text": {"type": "string"},
                    "submit": {"type": "boolean"},
                },
                "required": ["selector", "text"],
            },
            handler=_browser_fill,
        ),
        Tool(
            name="browser_press",
            description="Press a keyboard key on the focused element (e.g. Enter, Tab, Escape).",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=_browser_press,
        ),
        Tool(
            name="browser_screenshot",
            description="Save a PNG screenshot into the workspace (default artifacts/browser-<ts>.png).",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "full_page": {"type": "boolean"},
                },
            },
            handler=_browser_screenshot,
        ),
        Tool(
            name="browser_close",
            description="Close the browser session for this agent.",
            parameters={"type": "object", "properties": {}},
            handler=_browser_close,
        ),
    ]
