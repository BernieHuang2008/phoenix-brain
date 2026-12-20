from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from ai import skill_env
from skills import loader as skill_loader
from skills import registry as skill_registry

ROOT = Path(__file__).resolve().parents[1]


def test_shipped_skill_packages_registered():
    names = {skill.name for skill in skill_registry.list_skills()}
    assert "deepseek-asr" in names
    assert "paddleocr" in names
    asr = skill_loader.load_skill("deepseek-asr")
    assert "/skills/deepseek-asr/scripts/transcribe.sh" in asr
    ocr = skill_loader.load_skill("paddleocr")
    assert "/skills/paddleocr/scripts/paddleocr_mcp.py" in ocr
    assert "PaddleOCR-VL-1.8" in ocr and "PP-OCRv6" in ocr and "PP-StructureV3" in ocr


def test_skill_env_store_and_fallback(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_SECRET", "skill-secret")
    data = skill_env.public_skill_env()
    keys = {field["key"] for field in data["fields"]}
    assert {
        "DEEPSEEK_API_KEY",
        "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN",
        "PADDLEOCR_MCP_MODEL",
        "PADDLEOCR_MCP_PPOCR_SOURCE",
    } <= keys
    skill_env.update_skill_env(
        {
            "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN": "aistudio-token-1234",
            "PADDLEOCR_MCP_MODEL": "PP-OCRv6",
            "PADDLEOCR_MCP_PPOCR_SOURCE": "aistudio",
        }
    )
    raw = (Path(os.environ["DATA_DIR"]) / "settings" / "skill_env.json").read_text()
    assert "enc:v1:" in raw and "aistudio-token-1234" not in raw
    values = skill_env.get_skill_env()
    assert values["PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN"] == "aistudio-token-1234"
    assert values["PADDLEOCR_MCP_MODEL"] == "PP-OCRv6"

    # fallback: DeepSeek ASR key from a configured DeepSeek model
    from ai import store as model_store
    from ai.models import ModelCreate

    model_store.create_model(
        ModelCreate(
            name="DeepSeek",
            api_base="https://api.deepseek.com",
            model="deepseek-flash",
            api_key="sk-deepseek-model",
        )
    )
    assert skill_env.get_skill_env()["DEEPSEEK_API_KEY"] == "sk-deepseek-model"


def test_asr_script_with_mock_api(tmp_path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            body = self.rfile.read(length)
            assert self.path == "/v1/tools/asr"
            assert self.headers.get("Authorization") == "Bearer test-key"
            assert b'name="file"' in body
            payload = json.dumps(
                {"request_id": "r1", "text": "hello transcript", "duration_ms": 1234}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        wav = tmp_path / "audio.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                str(wav),
            ],
            check=True,
        )
        env = os.environ.copy()
        env["DEEPSEEK_API_KEY"] = "test-key"
        env["DEEPSEEK_API_BASE"] = f"http://127.0.0.1:{server.server_address[1]}"
        out = tmp_path / "out.txt"
        script = ROOT / "skills" / "packages" / "deepseek-asr" / "scripts" / "transcribe.sh"
        result = subprocess.run(
            ["bash", str(script), str(wav), "--output", str(out)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert "hello transcript" in result.stdout
        assert out.read_text(encoding="utf-8").strip() == "hello transcript"

        result_json = subprocess.run(
            ["bash", str(script), str(wav), "--json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        data = json.loads(result_json.stdout)
        assert data["text"] == "hello transcript"
        assert data["segments"] == 1
        assert data["estimated_cost_usd"] > 0
    finally:
        server.shutdown()


def test_paddleocr_script_with_fake_mcp(tmp_path):
    fake_server = tmp_path / "fake_mcp.py"
    fake_server.write_text(
        """
import json, os, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    if "id" not in msg:
        continue
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {}}
    elif method == "tools/list":
        result = {"tools": [{"name": "paddleocr_vl"}, {"name": "ocr"}, {"name": "pp_structurev3"}]}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        result = {"content": [{"type": "text", "text": f"OCR_OK tool={name} model={os.getenv('PADDLEOCR_MCP_MODEL')} source={os.getenv('PADDLEOCR_MCP_PPOCR_SOURCE')} file={os.path.basename(str(args.get('input_data')))}"}], "isError": False}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
""".strip()
        + "\n",
        encoding="utf-8",
    )
    image = tmp_path / "page.png"
    image.write_bytes(b"fake-png")
    script = ROOT / "skills" / "packages" / "paddleocr" / "scripts" / "paddleocr_mcp.py"
    env = os.environ.copy()
    env["PADDLEOCR_MCP_COMMAND"] = sys.executable
    env["PADDLEOCR_MCP_ARGS"] = str(fake_server)
    env["PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN"] = "test-token"
    env["PADDLEOCR_MCP_MODEL"] = "PaddleOCR-VL-1.8"
    env["PADDLEOCR_MCP_PPOCR_SOURCE"] = "aistudio"
    env["PADDLEOCR_STATE_FILE"] = str(tmp_path / "state.json")

    out = tmp_path / "out.md"
    result = subprocess.run(
        [sys.executable, str(script), str(image), "--output", str(out)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "OCR_OK tool=paddleocr_vl model=PaddleOCR-VL-1.8 source=aistudio file=page.png" in result.stdout
    assert "OCR_OK" in out.read_text(encoding="utf-8")

    for model, tool in (("PP-OCRv6", "ocr"), ("PP-StructureV3", "pp_structurev3")):
        res = subprocess.run(
            [sys.executable, str(script), str(image), "--model", model],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res.returncode == 0, res.stderr
        assert f"tool={tool} " in res.stdout


def _write_mock_mcp(tmp_path: Path) -> Path:
    server = tmp_path / "mock_mcp.py"
    server.write_text(
        """
import json, os, sys, time
from pathlib import Path

mode = os.getenv("FAKE_MCP_MODE", "ok")
log_path = os.getenv("FAKE_MCP_LOG", "")

def log(value):
    if log_path:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(value + "\\n")

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    if "id" not in msg:
        continue
    method = msg.get("method")
    params = msg.get("params") or {}
    model = os.getenv("PADDLEOCR_MCP_MODEL", "")
    if method == "initialize":
        if mode == "unsupported" and model == "PaddleOCR-VL-1.8":
            print(f"Failed to start the server: Unsupported model: {model}", file=sys.stderr, flush=True)
            sys.exit(1)
        result = {"protocolVersion": "2024-11-05", "capabilities": {}}
    elif method == "tools/list":
        result = {"tools": [{"name": "paddleocr_vl"}, {"name": "ocr"}, {"name": "pp_structurev3"}]}
    elif method == "tools/call":
        log(model)
        name = params.get("name")
        if mode == "quota" and model == "PaddleOCR-VL-1.8":
            result = {"content": [{"type": "text", "text": "Daily quota exhausted for today"}], "isError": True}
        elif mode == "all_quota":
            result = {"content": [{"type": "text", "text": "Daily quota exhausted"}], "isError": True}
        elif mode == "queue":
            counter = Path(os.getenv("FAKE_MCP_COUNTER", "/tmp/fake_mcp_counter"))
            count = int(counter.read_text()) if counter.exists() else 0
            count += 1
            counter.write_text(str(count))
            if count <= 2:
                result = {"content": [{"type": "text", "text": "OCR queue is full, please try again later"}], "isError": True}
            else:
                result = {"content": [{"type": "text", "text": f"OCR_OK tool={name} retries={count}"}], "isError": False}
        elif mode == "auth":
            result = {"content": [{"type": "text", "text": "Invalid access token"}], "isError": True}
        else:
            result = {"content": [{"type": "text", "text": f"OCR_OK tool={name} model={model}"}], "isError": False}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return server


def _paddle_env(tmp_path: Path, monkeypatch, fake_server: Path, **extra: str) -> dict[str, str]:
    monkeypatch.setenv("PADDLEOCR_MCP_COMMAND", sys.executable)
    monkeypatch.setenv("PADDLEOCR_MCP_ARGS", str(fake_server))
    monkeypatch.setenv("PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("PADDLEOCR_MCP_PPOCR_SOURCE", "aistudio")
    monkeypatch.setenv("PADDLEOCR_STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setenv("PADDLEOCR_MCP_RETRY_BASE_SECONDS", "0")
    monkeypatch.setenv("PADDLEOCR_MCP_MAX_RETRIES", "2")
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    return os.environ.copy()


def test_paddleocr_quota_fallback_and_daily_state(tmp_path, monkeypatch):
    image = tmp_path / "page.png"
    image.write_bytes(b"fake-png")
    script = ROOT / "skills" / "packages" / "paddleocr" / "scripts" / "paddleocr_mcp.py"
    fake = _write_mock_mcp(tmp_path)
    log = tmp_path / "calls.log"
    env = _paddle_env(
        tmp_path,
        monkeypatch,
        fake,
        FAKE_MCP_MODE="quota",
        FAKE_MCP_LOG=str(log),
        PADDLEOCR_MCP_MODEL="PaddleOCR-VL-1.8",
    )
    result = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "OCR_OK tool=ocr" in result.stdout
    assert log.read_text(encoding="utf-8").splitlines() == ["PaddleOCR-VL-1.8", "PP-OCRv6"]
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["models"]["PaddleOCR-VL-1.8"]["quota_exhausted"] is True

    # second call in the same day skips the quota-exhausted model immediately
    log.write_text("", encoding="utf-8")
    result2 = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result2.returncode == 0, result2.stderr
    assert log.read_text(encoding="utf-8").splitlines() == ["PP-OCRv6"]


def test_paddleocr_unsupported_model_fallback(tmp_path, monkeypatch):
    image = tmp_path / "page.png"
    image.write_bytes(b"fake-png")
    script = ROOT / "skills" / "packages" / "paddleocr" / "scripts" / "paddleocr_mcp.py"
    fake = _write_mock_mcp(tmp_path)
    env = _paddle_env(
        tmp_path,
        monkeypatch,
        fake,
        FAKE_MCP_MODE="unsupported",
        PADDLEOCR_MCP_MODEL="PaddleOCR-VL-1.8",
    )
    result = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "OCR_OK tool=ocr" in result.stdout
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["models"]["PaddleOCR-VL-1.8"]["unsupported"] is True


def test_paddleocr_queue_retry_automatic(tmp_path, monkeypatch):
    image = tmp_path / "page.png"
    image.write_bytes(b"fake-png")
    script = ROOT / "skills" / "packages" / "paddleocr" / "scripts" / "paddleocr_mcp.py"
    fake = _write_mock_mcp(tmp_path)
    counter = tmp_path / "counter"
    log = tmp_path / "calls.log"
    env = _paddle_env(
        tmp_path,
        monkeypatch,
        fake,
        FAKE_MCP_MODE="queue",
        FAKE_MCP_COUNTER=str(counter),
        FAKE_MCP_LOG=str(log),
        PADDLEOCR_MCP_MODEL="PP-OCRv6",
    )
    result = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "OCR_OK tool=ocr retries=3" in result.stdout
    assert len(log.read_text(encoding="utf-8").splitlines()) == 3
    assert counter.read_text() == "3"
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert "PP-OCRv6" not in state.get("models", {}) or not state["models"]["PP-OCRv6"].get("quota_exhausted")


def test_paddleocr_all_models_quota_and_auth(tmp_path, monkeypatch):
    image = tmp_path / "page.png"
    image.write_bytes(b"fake-png")
    script = ROOT / "skills" / "packages" / "paddleocr" / "scripts" / "paddleocr_mcp.py"
    fake = _write_mock_mcp(tmp_path)

    env = _paddle_env(
        tmp_path, monkeypatch, fake, FAKE_MCP_MODE="all_quota", PADDLEOCR_MCP_MODEL="auto"
    )
    result = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "all PaddleOCR models failed" in result.stderr
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert all(
        state["models"][model].get("quota_exhausted")
        for model in ("PaddleOCR-VL-1.8", "PP-OCRv6", "PP-StructureV3")
    )

    # auth errors abort immediately without trying the next model
    log = tmp_path / "auth-calls.log"
    env_auth = _paddle_env(
        tmp_path,
        monkeypatch,
        fake,
        FAKE_MCP_MODE="auth",
        FAKE_MCP_LOG=str(log),
        PADDLEOCR_MCP_MODEL="PaddleOCR-VL-1.8",
        PADDLEOCR_STATE_FILE=str(tmp_path / "state-auth.json"),
    )
    result_auth = subprocess.run(
        [sys.executable, str(script), str(image)],
        env=env_auth,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result_auth.returncode == 2
    assert "authentication failed" in result_auth.stderr
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
