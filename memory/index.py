from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from config import data_dir, ensure_data_layout
from memory import expertise
from memory.expertise import ExpertiseMeta

DIM = 256
TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _index_path() -> Path:
    ensure_data_layout()
    path = data_dir() / "indexes" / "expertise_index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _tokens(text: str) -> list[str]:
    raw = TOKEN_RE.findall(text.lower())
    tokens = list(raw)
    for a, b in zip(raw, raw[1:]):
        if (
            len(a) == 1
            and len(b) == 1
            and "\u4e00" <= a <= "\u9fff"
            and "\u4e00" <= b <= "\u9fff"
        ):
            tokens.append(a + b)
    return tokens


def _embed_local_one(text: str) -> list[float]:
    vector = [0.0] * DIM
    for token in _tokens(text):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vector))
    if norm > 0:
        vector = [v / norm for v in vector]
    return vector


def _embed_local(texts: list[str]) -> list[list[float]]:
    return [_embed_local_one(text) for text in texts]


def _api_config() -> tuple[str, str, str] | None:
    base = os.getenv("EMBEDDING_API_BASE", "").strip().rstrip("/")
    model = os.getenv("EMBEDDING_MODEL", "").strip()
    key = os.getenv("EMBEDDING_API_KEY", "").strip()
    if base and model:
        return base, key, model
    return None


def _embed_api(texts: list[str], base: str, key: str, model: str) -> list[list[float]]:
    url = base if base.endswith("/embeddings") else f"{base}/embeddings"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    with httpx.Client(timeout=60) as client:
        response = client.post(
            url, headers=headers, json={"model": model, "input": texts}
        )
    if response.is_error:
        raise RuntimeError(
            f"embedding API error {response.status_code}: {response.text[:300]}"
        )
    data = response.json().get("data") or []
    data = sorted(data, key=lambda item: item.get("index", 0))
    vectors = [item.get("embedding") for item in data]
    if len(vectors) != len(texts) or any(not isinstance(v, list) for v in vectors):
        raise RuntimeError("embedding API returned unexpected data")
    return [[float(x) for x in vector] for vector in vectors]


def embed_texts(texts: list[str]) -> tuple[list[list[float]], str]:
    config = _api_config()
    if config:
        base, key, model = config
        try:
            return _embed_api(texts, base, key, model), f"api:{model}"
        except Exception:  # noqa: BLE001
            pass
    return _embed_local(texts), "local-hash-v1"


def embed(text: str) -> list[float]:
    vectors, _ = embed_texts([text])
    return vectors[0]


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _expertise_text(item: expertise.ExpertiseDetail) -> str:
    return "\n".join(
        [
            item.id,
            item.name,
            item.description,
            " ".join(item.tags),
            " ".join(item.triggers),
            item.project or "",
            item.guide[:4000],
        ]
    )


def rebuild_expertise_index() -> dict[str, Any]:
    texts: list[str] = []
    ids: list[str] = []
    updated: list[str] = []
    for meta in expertise.list_expertise():
        try:
            detail = expertise.get_expertise(meta.id)
        except (FileNotFoundError, ValueError):
            continue
        ids.append(meta.id)
        updated.append(meta.updated_at)
        texts.append(_expertise_text(detail))
    vectors, provider = embed_texts(texts)
    items = {
        expertise_id: {"updated_at": updated[index], "vector": vectors[index]}
        for index, expertise_id in enumerate(ids)
    }
    payload = {
        "updated_at": utc_now(),
        "dim": len(vectors[0]) if vectors else DIM,
        "embedding": provider,
        "items": items,
    }
    path = _index_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    tmp.replace(path)
    return payload


def _load_index() -> dict[str, Any]:
    path = _index_path()
    if not path.is_file():
        return rebuild_expertise_index()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data
    except (OSError, ValueError):
        pass
    return rebuild_expertise_index()


def search_expertise(
    query: str, *, project: str | None = None, limit: int = 10
) -> list[ExpertiseMeta]:
    items = expertise.list_expertise(project=project)
    if not query.strip():
        return items[:limit]
    by_id = {item.id: item for item in items}
    index = _load_index()
    query_vectors, provider = embed_texts([query])
    query_vector = query_vectors[0]
    if index.get("embedding") != provider or (
        index.get("dim") and index.get("dim") != len(query_vector)
    ):
        index = rebuild_expertise_index()
    scored: list[tuple[float, str]] = []
    for expertise_id, entry in index.get("items", {}).items():
        if expertise_id not in by_id:
            continue
        vector = entry.get("vector") if isinstance(entry, dict) else None
        if not isinstance(vector, list) or len(vector) != len(query_vector):
            continue
        score = _cosine(query_vector, [float(v) for v in vector])
        if score > 0.05:
            scored.append((score, expertise_id))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        needle = query.lower().strip()
        for item in items:
            try:
                detail = expertise.get_expertise(item.id)
            except (FileNotFoundError, ValueError):
                continue
            haystack = _expertise_text(detail).lower()
            if needle in haystack:
                scored.append((0.01, item.id))
    return [by_id[eid] for _, eid in scored[:limit]]
