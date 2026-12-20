from __future__ import annotations

import asyncio
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from config import data_dir
from tools.browser import browser_tools, close_browser
from tools.registry import ToolContext, ToolRegistry


def _has_browser() -> bool:
    from tools.browser import _find_browser

    return _find_browser() is not None


@pytest.mark.skipif(not _has_browser(), reason="chromium/chrome not installed")
def test_browser_tools_real_chromium():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            html = (
                "<html><head><title>Browser Test</title></head><body>"
                "<h1>Hello Browser</h1><input id='q'>"
                "<button id='btn' onclick=\"document.getElementById('q').value='clicked'\">Click</button>"
                "<a href='/next'>Next</a></body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    workspace = data_dir() / "tmp" / "browser-ws"
    workspace.mkdir(parents=True, exist_ok=True)
    registry = ToolRegistry()
    for tool in browser_tools():
        registry.register(tool)
    ctx = ToolContext(
        session_id="browser-test", agent_id="agent-1", workspace=workspace
    )

    async def main():
        try:
            out = await registry.execute(
                "browser_open", {"url": f"http://127.0.0.1:{port}/"}, ctx
            )
            assert "Hello Browser" in out and "Next" in out
            await registry.execute(
                "browser_fill", {"selector": "#q", "text": "hello"}, ctx
            )
            await registry.execute("browser_click", {"selector": "#btn"}, ctx)
            shot = await registry.execute(
                "browser_screenshot", {"path": "shot.png"}, ctx
            )
            assert "Screenshot saved" in shot
            assert (workspace / "shot.png").stat().st_size > 100
        finally:
            await close_browser("browser-test", "agent-1")

    try:
        asyncio.run(main())
    finally:
        server.shutdown()
        shutil.rmtree(workspace, ignore_errors=True)
