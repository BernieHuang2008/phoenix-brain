from __future__ import annotations

from fastapi.testclient import TestClient

from main import app


def test_api_smoke_and_auth(monkeypatch):
    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert "docker" in health.json()

    created = client.post(
        "/api/sessions", json={"title": "API test", "goal": "smoke"}
    )
    assert created.status_code == 200
    sid = created.json()["id"]
    patched = client.patch(
        f"/api/sessions/{sid}", json={"title": "Renamed", "goal": "changed"}
    )
    assert patched.status_code == 200 and patched.json()["title"] == "Renamed"
    assert client.get(f"/api/sessions/{sid}/reply").json() is None
    assert client.get("/api/prompts").status_code == 200
    assert len(client.get("/api/prompts").json()) >= 4
    assert client.get("/api/expertise").status_code == 200
    assert client.get("/api/skills").status_code == 200
    usage = client.get(f"/api/sessions/{sid}/usage")
    assert usage.status_code == 200
    assert usage.json()["calls"] == 0 and usage.json()["cost_usd"] == 0

    from config import data_dir

    artifact = data_dir() / "sessions" / sid / "workspace" / "report.txt"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text("artifact body", encoding="utf-8")
    download = client.get(
        f"/api/sessions/{sid}/artifacts/download", params={"path": "workspace/report.txt"}
    )
    assert download.status_code == 200 and download.text == "artifact body"
    assert (
        client.get(
            f"/api/sessions/{sid}/artifacts/download",
            params={"path": "../meta.json"},
        ).status_code
        == 400
    )

    monkeypatch.setenv("ACCESS_KEY", "secret-key")
    assert client.get("/api/sessions").status_code == 401
    assert (
        client.get("/api/sessions", headers={"X-Access-Key": "secret-key"}).status_code
        == 200
    )
    assert (
        client.get(
            "/api/sessions", headers={"Authorization": "Bearer secret-key"}
        ).status_code
        == 200
    )
    assert client.get("/api/health").status_code == 200
