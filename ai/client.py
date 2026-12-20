from __future__ import annotations

import httpx

from ai.models import ModelConfig


def _normalize_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return ""


def _normalize_tool_calls(raw: object) -> list[dict[str, object]] | None:
    if not isinstance(raw, list) or not raw:
        return None
    normalized: list[dict[str, object]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = function.get("name") or item.get("name")
        if not name:
            continue
        arguments = function.get("arguments")
        if arguments is None:
            arguments = "{}"
        elif not isinstance(arguments, str):
            arguments = __import__("json").dumps(arguments, ensure_ascii=False)
        normalized.append(
            {
                "id": str(item.get("id") or ""),
                "type": "function",
                "function": {"name": str(name), "arguments": arguments},
            }
        )
    return normalized or None


async def chat_completion_message(
    config: ModelConfig,
    messages: list[dict[str, object]],
    *,
    tools: list[dict[str, object]] | None = None,
    tool_choice: str = "auto",
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> dict[str, object]:
    base = config.api_base.rstrip("/")
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    effective_max_tokens = max_tokens if max_tokens is not None else config.max_tokens
    payload: dict[str, object] = {
        "model": config.model,
        "messages": messages,
        "stream": False,
    }
    if effective_max_tokens is not None and effective_max_tokens > 0:
        payload["max_tokens"] = effective_max_tokens
    temp = config.temperature if temperature is None else temperature
    if temp is not None:
        payload["temperature"] = temp
    from ai.billing import detect_provider

    provider = detect_provider(config)
    if provider == "deepseek":
        effort_map = {"off": "none", "low": "low", "medium": "medium", "high": "high"}
        payload["reasoning_effort"] = effort_map.get(config.thinking_effort, "medium")
    elif config.thinking_effort != "off":
        payload["reasoning_effort"] = config.thinking_effort
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice

    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"model request failed: {exc}") from exc

    if response.is_error:
        raise RuntimeError(
            f"model API error {response.status_code}: {response.text[:500]}"
        )

    try:
        data = response.json()
        message = data["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"unexpected model response: {response.text[:500]}") from exc

    if not isinstance(message, dict):
        raise RuntimeError(f"unexpected model response: {response.text[:500]}")

    reasoning = (
        message.get("reasoning_content")
        or message.get("reasoning")
        or message.get("thinking")
    )
    usage = data.get("usage") if isinstance(data, dict) else None
    return {
        "role": "assistant",
        "content": _normalize_content(message.get("content")),
        "reasoning_content": _normalize_content(reasoning) if reasoning else "",
        "tool_calls": _normalize_tool_calls(message.get("tool_calls")),
        "usage": usage if isinstance(usage, dict) else {},
        "response_model": str(data.get("model") or config.model),
        "created": data.get("created"),
    }


async def chat_completion(
    config: ModelConfig,
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> str:
    message = await chat_completion_message(
        config,
        messages,  # type: ignore[arg-type]
        max_tokens=max_tokens,
        temperature=temperature,
    )
    content = message.get("content")
    return content if isinstance(content, str) else ""
