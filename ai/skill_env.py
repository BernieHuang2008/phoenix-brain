from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from ai import store as model_store
from ai.billing import detect_provider
from ai.secrets import decrypt_secret, encrypt_secret
from config import data_dir, ensure_data_layout
from sessions.models import utc_now

ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

SECRET_KEYS = {
    "DEEPSEEK_API_KEY",
    "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN",
    "PADDLEOCR_MCP_QIANFAN_API_KEY",
}

KNOWN_FIELDS: list[dict[str, Any]] = [
    {
        "key": "DEEPSEEK_API_KEY",
        "label": "DeepSeek ASR API 密钥",
        "secret": True,
        "default": "",
    },
    {
        "key": "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN",
        "label": "PaddleOCR AI Studio Access Token",
        "secret": True,
        "default": "",
    },
    {
        "key": "PADDLEOCR_MCP_MODEL",
        "label": "PaddleOCR 模型",
        "secret": False,
        "default": "PaddleOCR-VL-1.8",
    },
    {
        "key": "PADDLEOCR_MCP_PPOCR_SOURCE",
        "label": "PaddleOCR 推理来源",
        "secret": False,
        "default": "aistudio",
    },
]


def _store_path() -> Path:
    ensure_data_layout()
    path = data_dir() / "settings" / "skill_env.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_raw() -> dict[str, str]:
    path = _store_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def _save_raw(values: dict[str, str]) -> None:
    path = _store_path()
    payload: dict[str, str] = {}
    for key, value in values.items():
        payload[key] = encrypt_secret(value) if key in SECRET_KEYS else value
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def _models_deepseek_key() -> str:
    try:
        models = model_store.list_models()
    except Exception:  # noqa: BLE001
        return ""
    for public in models:
        try:
            config = model_store.get_model(public.id)
        except Exception:  # noqa: BLE001
            continue
        if detect_provider(config) == "deepseek" and config.api_key:
            return config.api_key
    return ""


def get_skill_env() -> dict[str, str]:
    raw = _load_raw()
    values: dict[str, str] = {}
    for field in KNOWN_FIELDS:
        key = field["key"]
        value = raw.get(key, "")
        if value:
            try:
                value = decrypt_secret(value)
            except RuntimeError:
                value = ""
        if not value and field["default"]:
            value = field["default"]
        if value:
            values[key] = value
    for key, value in raw.items():
        if key not in values and value:
            try:
                values[key] = decrypt_secret(value)
            except RuntimeError:
                continue
    if not values.get("DEEPSEEK_API_KEY"):
        fallback = _models_deepseek_key()
        if fallback:
            values["DEEPSEEK_API_KEY"] = fallback
    return values


def public_skill_env() -> dict[str, Any]:
    raw = _load_raw()
    values: dict[str, str] = {}
    for key, value in raw.items():
        try:
            values[key] = decrypt_secret(value)
        except RuntimeError:
            values[key] = ""
    fields = []
    for field in KNOWN_FIELDS:
        key = field["key"]
        value = values.get(key) or field["default"] or ""
        is_secret = bool(field["secret"])
        fields.append(
            {
                "key": key,
                "label": field["label"],
                "secret": is_secret,
                "configured": bool(value),
                "hint": f"...{value[-4:]}" if value and is_secret else "",
                "value": None if is_secret else value,
            }
        )
    return {"fields": fields}


def update_skill_env(updates: dict[str, str]) -> dict[str, Any]:
    raw = _load_raw()
    for key, value in updates.items():
        key = key.strip()
        if not ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"invalid environment variable name: {key}")
        value = str(value)
        if value == "":
            raw.pop(key, None)
            continue
        raw[key] = value
    _save_raw(raw)
    return public_skill_env()
