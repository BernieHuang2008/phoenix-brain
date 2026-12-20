from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ai import billing
from ai.client import chat_completion_message
from ai.models import ModelConfig
from sessions import store


def _config(**overrides) -> ModelConfig:
    base = {
        "id": "m1",
        "name": "DeepSeek",
        "api_base": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "api_key": "k",
        "provider": "auto",
        "thinking_effort": "medium",
        "max_tokens": 4096,
        "temperature": 0.7,
        "created_at": "now",
        "updated_at": "now",
    }
    base.update(overrides)
    return ModelConfig(**base)


def test_deepseek_cost_peak_and_cache():
    config = _config()
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 500,
        "total_tokens": 1500,
        "prompt_cache_hit_tokens": 200,
        "prompt_cache_miss_tokens": 800,
        "completion_tokens_details": {"reasoning_tokens": 100},
    }
    deep_night = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)  # weekend off-peak
    result = billing.compute_cost_usd(config, usage, timestamp=deep_night)
    expected_off = (
        200 / 1e6 * 0.003 + 800 / 1e6 * 0.15 + 500 / 1e6 * 0.60
    )
    assert result["peak"] is False
    assert result["pricing_known"] is True
    assert result["cost_usd"] == pytest.approx(expected_off)
    assert result["reasoning_tokens"] == 100

    weekday_peak = datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)  # Monday 02:00 UTC
    peak_result = billing.compute_cost_usd(config, usage, timestamp=weekday_peak)
    expected_peak = (
        200 / 1e6 * 0.006 + 800 / 1e6 * 0.30 + 500 / 1e6 * 1.20
    )
    assert peak_result["peak"] is True
    assert peak_result["cost_usd"] == pytest.approx(expected_peak)


def test_record_usage_and_summary():
    session = store.create_session(title="Billing", goal="cost")
    config = _config()
    reply = {
        "usage": {
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "prompt_cache_hit_tokens": 100,
            "prompt_cache_miss_tokens": 900,
        },
        "response_model": "deepseek-flash",
    }
    entry = billing.record_usage(session.id, "agent-1", config, reply)
    assert entry and entry["pricing_known"] is True
    summary = store.get_usage_summary(session.id)
    assert summary["calls"] == 1
    assert summary["prompt_tokens"] == 1000
    assert summary["cost_usd"] == pytest.approx(entry["cost_usd"])


def test_deepseek_and_openai_payload_compat():
    captured: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length))
            captured.append(body)
            payload = {
                "id": "x",
                "model": "deepseek-flash",
                "created": 1793084842,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 7,
                    "completion_tokens": 11,
                    "total_tokens": 18,
                    "prompt_tokens_details": {"cached_tokens": 2},
                    "prompt_cache_hit_tokens": 2,
                    "prompt_cache_miss_tokens": 5,
                    "completion_tokens_details": {"reasoning_tokens": 4},
                },
            }
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        ds = _config(
            api_base=f"http://127.0.0.1:{port}",
            provider="auto",
            thinking_effort="off",
        )
        reply = asyncio.run(
            chat_completion_message(ds, [{"role": "user", "content": "hi"}])
        )
        assert captured[0]["reasoning_effort"] == "none"
        assert reply["usage"]["prompt_cache_hit_tokens"] == 2
        assert reply["usage"]["completion_tokens_details"]["reasoning_tokens"] == 4
        assert reply["response_model"] == "deepseek-flash"
        assert reply["created"] == 1793084842

        oa = _config(
            api_base=f"http://127.0.0.1:{port}/v1",
            model="gpt-4o-mini",
            provider="openai",
            thinking_effort="off",
        )
        asyncio.run(chat_completion_message(oa, [{"role": "user", "content": "hi"}]))
        assert "reasoning_effort" not in captured[1]
        assert captured[1]["model"] == "gpt-4o-mini"
    finally:
        server.shutdown()


def test_openai_unknown_pricing():
    config = _config(provider="openai", api_base="https://api.openai.com/v1", model="gpt-4o-mini")
    result = billing.compute_cost_usd(
        config, {"prompt_tokens": 10, "completion_tokens": 10}
    )
    assert result["pricing_known"] is False
    assert result["cost_usd"] == 0.0


def test_max_tokens_unlimited_omits_field():
    captured: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            captured.append(json.loads(self.rfile.read(length)))
            data = json.dumps(
                {
                    "id": "x",
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        unlimited = _config(
            api_base=f"http://127.0.0.1:{port}",
            max_tokens=-1,
        )
        asyncio.run(chat_completion_message(unlimited, [{"role": "user", "content": "hi"}]))
        assert "max_tokens" not in captured[0]

        limited = _config(
            api_base=f"http://127.0.0.1:{port}",
            max_tokens=777,
        )
        asyncio.run(chat_completion_message(limited, [{"role": "user", "content": "hi"}]))
        assert captured[1]["max_tokens"] == 777
    finally:
        server.shutdown()
