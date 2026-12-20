from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from ai.models import ModelConfig

# Prices in USD per 1M tokens from DeepSeek API docs (Models & Pricing, Dec 2026).
DEEPSEEK_PRICING: dict[str, dict[str, dict[str, float]]] = {
    "deepseek-flash": {
        "cache_hit": {"off_peak": 0.003, "peak": 0.006},
        "cache_miss": {"off_peak": 0.15, "peak": 0.30},
        "output": {"off_peak": 0.60, "peak": 1.20},
    },
    "deepseek-v4-pro": {
        "cache_hit": {"off_peak": 0.022, "peak": 0.044},
        "cache_miss": {"off_peak": 0.66, "peak": 1.32},
        "output": {"off_peak": 1.98, "peak": 3.96},
    },
}

DEEPSEEK_MODEL_ALIASES = {
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-v4-flash-vision-exp": "deepseek-flash",
    "deepseek-v4-pro": "deepseek-v4-pro",
    "deepseek-flash": "deepseek-flash",
}


def detect_provider(config: ModelConfig) -> str:
    if config.provider in ("deepseek", "openai"):
        return config.provider
    haystack = f"{config.api_base} {config.model}".lower()
    if "deepseek" in haystack:
        return "deepseek"
    return "openai"


def _holidays() -> set[str]:
    raw = os.getenv("DEEPSEEK_HOLIDAYS", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def is_deepseek_peak(dt: datetime) -> bool:
    dt = dt.astimezone(timezone.utc)
    if dt.weekday() >= 5:
        return False
    if dt.strftime("%Y-%m-%d") in _holidays():
        return False
    hour = dt.hour
    return 1 <= hour < 4 or 6 <= hour < 10


def _pricing_for(model_name: str) -> dict[str, dict[str, float]] | None:
    key = model_name.strip().lower()
    key = DEEPSEEK_MODEL_ALIASES.get(key, key)
    return DEEPSEEK_PRICING.get(key)


def _timestamp_from(reply: dict[str, Any], timestamp: datetime | None) -> datetime:
    if timestamp is not None:
        return timestamp.astimezone(timezone.utc)
    created = reply.get("created")
    if isinstance(created, (int, float)) and created > 0:
        try:
            return datetime.fromtimestamp(float(created), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    return datetime.now(timezone.utc)


def compute_cost_usd(
    config: ModelConfig,
    usage: dict[str, Any] | None,
    *,
    reply: dict[str, Any] | None = None,
    timestamp: datetime | None = None,
) -> dict[str, Any]:
    reply = reply or {}
    usage = usage if isinstance(usage, dict) else {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
    prompt_details = usage.get("prompt_tokens_details")
    if not isinstance(prompt_details, dict):
        prompt_details = {}
    cache_hit = usage.get("prompt_cache_hit_tokens")
    if cache_hit is None:
        cache_hit = prompt_details.get("cached_tokens", 0)
    cache_hit = int(cache_hit or 0)
    cache_miss = usage.get("prompt_cache_miss_tokens")
    if cache_miss is None:
        cache_miss = max(prompt_tokens - cache_hit, 0)
    cache_miss = int(cache_miss or 0)
    completion_details = usage.get("completion_tokens_details")
    if not isinstance(completion_details, dict):
        completion_details = {}
    reasoning_tokens = int(completion_details.get("reasoning_tokens") or 0)

    provider = detect_provider(config)
    response_model = str(reply.get("response_model") or config.model)
    when = _timestamp_from(reply, timestamp)
    peak = is_deepseek_peak(when)
    pricing_known = False
    cost_usd = 0.0

    direct_cost = usage.get("cost_usd", usage.get("total_cost", usage.get("cost")))
    if isinstance(direct_cost, (int, float)):
        cost_usd = float(direct_cost)
        pricing_known = True
    elif provider == "deepseek":
        pricing = _pricing_for(config.model) or _pricing_for(response_model)
        if pricing:
            tier = "peak" if peak else "off_peak"
            cost_usd = (
                cache_hit / 1_000_000 * pricing["cache_hit"][tier]
                + cache_miss / 1_000_000 * pricing["cache_miss"][tier]
                + completion_tokens / 1_000_000 * pricing["output"][tier]
            )
            pricing_known = True

    return {
        "provider": provider,
        "response_model": response_model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cache_hit_tokens": cache_hit,
        "cache_miss_tokens": cache_miss,
        "reasoning_tokens": reasoning_tokens,
        "peak": peak,
        "pricing_known": pricing_known,
        "cost_usd": round(cost_usd, 10),
    }


def record_usage(
    session_id: str,
    agent_id: str | None,
    config: ModelConfig,
    reply: dict[str, Any],
) -> dict[str, Any] | None:
    usage = reply.get("usage")
    if not isinstance(usage, dict) or not usage:
        return None
    from sessions import store as session_store

    computed = compute_cost_usd(config, usage, reply=reply)
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "agent_id": agent_id,
        "model_id": config.id,
        "configured_model": config.model,
        "usage": usage,
        **computed,
    }
    try:
        session_store.append_usage(session_id, entry)
    except Exception:  # noqa: BLE001
        return None
    return entry
