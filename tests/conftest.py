from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ACCESS_KEY", raising=False)
    monkeypatch.delenv("CREDENTIAL_SECRET", raising=False)
    monkeypatch.delenv("EMBEDDING_API_BASE", raising=False)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    monkeypatch.setenv("REFLECTION_ENABLED", "0")
    monkeypatch.setenv("CONTAINER_CLEANUP", "keep")
    yield
