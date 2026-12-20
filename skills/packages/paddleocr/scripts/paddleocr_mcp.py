#!/usr/bin/env python3
"""Resilient MCP stdio client for the PaddleOCR MCP server (stdlib only).

Automatically:
- tries models in order: PaddleOCR-VL-1.8 -> PP-OCRv6 -> PP-StructureV3
- remembers daily quota exhaustion / unsupported models in a shared cache
- retries busy/queue-full/rate-limited requests with exponential backoff
- falls back to the next model on quota/model/transient failure
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_MODEL_CHAIN = ["PaddleOCR-VL-1.8", "PP-OCRv6", "PP-StructureV3"]


def tool_for_model(model: str) -> str:
    lowered = model.strip().lower()
    if lowered.startswith("paddleocr-vl") or lowered == "paddleocr-vl":
        return "paddleocr_vl"
    if "structure" in lowered:
        return "pp_structurev3"
    return "ocr"


def build_model_chain(requested: str | None) -> list[str]:
    raw = (requested or "").strip()
    if not raw or raw.lower() == "auto":
        return list(DEFAULT_MODEL_CHAIN)
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if len(parts) > 1:
        return parts
    first = parts[0]
    return [first] + [model for model in DEFAULT_MODEL_CHAIN if model != first]


def _state_date() -> str:
    try:
        offset = float(os.getenv("PADDLEOCR_QUOTA_TZ_OFFSET_HOURS", "8"))
    except ValueError:
        offset = 8.0
    return (datetime.now(timezone.utc) + timedelta(hours=offset)).strftime("%Y-%m-%d")


def _state_path() -> Path:
    override = os.getenv("PADDLEOCR_STATE_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    candidates = [Path("/cache") / "paddleocr", Path.cwd() / ".cache" / "paddleocr"]
    for directory in candidates:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            probe = directory / ".write-test"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return directory / "state.json"
        except OSError:
            continue
    return Path(tempfile.gettempdir()) / "paddleocr-state.json"


def _load_state(path: Path) -> dict[str, Any]:
    today = _state_date()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or data.get("date") != today:
        return {"date": today, "models": {}}
    if not isinstance(data.get("models"), dict):
        data["models"] = {}
    return data


def _save_state(path: Path, state: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _model_state(state: dict[str, Any], model: str) -> dict[str, Any]:
    models = state.setdefault("models", {})
    entry = models.get(model)
    if not isinstance(entry, dict):
        entry = {}
        models[model] = entry
    return entry


def classify_error(message: str) -> str:
    low = (message or "").lower()
    if any(
        token in low
        for token in (
            "unauthorized",
            "invalid token",
            "invalid access token",
            "access token is required",
            "token is required",
            "authentication",
            "auth failed",
            "permission denied",
            "forbidden",
            "http 401",
            "http 403",
            " 401 ",
            " 403 ",
        )
    ):
        return "auth"
    if any(
        token in low
        for token in (
            "unsupported model",
            "model is not supported",
            "unknown model",
            "invalid model",
            "no such model",
            "unsupported inference",
            "is not supported with",
        )
    ):
        return "unsupported"
    if any(
        token in low
        for token in (
            "rate limit",
            "too many requests",
            "queue is full",
            "queue full",
            "queue",
            "server is busy",
            "service busy",
            "busy",
            "overload",
            "temporarily unavailable",
            "service unavailable",
            "resource unavailable",
            "try again",
            "timed out",
            "timeout",
            "http 429",
            "http 503",
            "http 504",
            " 429 ",
            " 503 ",
            " 504 ",
            "队列",
            "繁忙",
            "限流",
            "稍后重试",
        )
    ):
        return "busy"
    if any(
        token in low
        for token in (
            "quota",
            "daily limit",
            "daily",
            "limit exceeded",
            "exceeded limit",
            "usage limit",
            "no remaining",
            "insufficient balance",
            "余额不足",
            "额度",
            "配额",
            "限额",
            "次数已用完",
            "次数用完",
            "已达上限",
            "上限",
        )
    ):
        return "quota"
    if any(
        token in low
        for token in (
            "file not found",
            "no such file",
            "relative path",
            "invalid input",
            "invalid_data",
            "unsupported base64",
            "base64",
            "input_data must",
            "only image and pdf",
            "not a valid",
            "unsupported file",
            "decode",
        )
    ):
        return "invalid"
    return "other"


def build_command(model: str, source: str) -> tuple[list[str], dict[str, str], Any]:
    env = os.environ.copy()
    env["PADDLEOCR_MCP_MODEL"] = model
    env["PADDLEOCR_MCP_PPOCR_SOURCE"] = source

    if source == "aistudio" and not env.get("PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN"):
        raise RuntimeError(
            "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN is not set. Configure it in "
            "Settings -> Skill keys (or set it in the environment)."
        )
    if source == "qianfan" and not env.get("PADDLEOCR_MCP_QIANFAN_API_KEY"):
        raise RuntimeError(
            "PADDLEOCR_MCP_QIANFAN_API_KEY is required for --source qianfan."
        )
    if source == "self_hosted" and not env.get("PADDLEOCR_MCP_SELF_HOSTED_BASE_URL"):
        raise RuntimeError(
            "PADDLEOCR_MCP_SELF_HOSTED_BASE_URL is required for --source self_hosted."
        )

    command_raw = env.get("PADDLEOCR_MCP_COMMAND", "uvx").strip() or "uvx"
    args_raw = env.get("PADDLEOCR_MCP_ARGS")
    if args_raw is None:
        args = ["--from", "paddleocr-mcp", "paddleocr_mcp"] if command_raw == "uvx" else []
    else:
        args = shlex.split(args_raw)
    command_parts = shlex.split(command_raw)
    executable = command_parts[0] if command_parts else command_raw

    if shutil.which(executable) is None:
        if executable == "uvx" and importlib.util.find_spec("paddleocr_mcp") is not None:
            command_parts = [sys.executable, "-m", "paddleocr_mcp"]
            args = []
        else:
            raise RuntimeError(
                f"command not found: {executable}. Install uvx "
                "(curl -LsSf https://astral.sh/uv/install.sh | sh) or set "
                "PADDLEOCR_MCP_COMMAND / PADDLEOCR_MCP_ARGS."
            )
    stderr_file = tempfile.TemporaryFile()
    return command_parts + args, env, stderr_file


class McpStdioClient:
    def __init__(self, cmd: list[str], env: dict[str, str], stderr_file: Any):
        self.stderr_file = stderr_file
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            text=True,
            bufsize=1,
            env=env,
        )
        self.counter = 0
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.reader = threading.Thread(target=self._read_stdout, daemon=True)
        self.reader.start()

    def _read_stdout(self) -> None:
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def stderr_text(self) -> str:
        try:
            self.stderr_file.flush()
            self.stderr_file.seek(0)
            return self.stderr_file.read().decode("utf-8", errors="replace")[-3000:]
        except Exception:
            return ""

    def send_notification(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "method": method, "params": params or {}},
                ensure_ascii=False,
            )
            + "\n"
        )
        self.proc.stdin.flush()

    def request(
        self, method: str, params: dict[str, Any] | None, timeout: float
    ) -> dict[str, Any]:
        assert self.proc.stdin is not None
        self.counter += 1
        request_id = self.counter
        self.proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": params or {},
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        self.proc.stdin.flush()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"timed out waiting for MCP response to {method} after {timeout:g}s"
                )
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty as exc:
                raise RuntimeError(
                    f"timed out waiting for MCP response to {method} after {timeout:g}s"
                ) from exc
            if line is None:
                stderr = self.stderr_text().strip()
                detail = f": {stderr}" if stderr else ""
                raise RuntimeError(
                    f"MCP server closed stdout during {method}{detail}"
                )
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise RuntimeError(f"MCP error for {method}: {message['error']}")
            result = message.get("result")
            return result if isinstance(result, dict) else {}

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass


def _call_once(
    *,
    model: str,
    source: str,
    input_path: Path,
    file_type: str,
    output_mode: str,
    runtime_params: dict[str, Any],
    images_dir: Path | None,
    timeout: float,
    verbose: bool,
) -> tuple[str | None, str | None]:
    try:
        cmd, env, stderr_file = build_command(model, source)
    except RuntimeError as exc:
        return None, str(exc)

    client: McpStdioClient | None = None
    try:
        if verbose:
            print(f"[paddleocr] launching MCP server for {model}: {shlex.join(cmd)}", file=sys.stderr)
        client = McpStdioClient(cmd, env, stderr_file)
        init_timeout = max(timeout, 120.0)
        client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "phoenix-brain-skill", "version": "0.2"},
            },
            init_timeout,
        )
        client.send_notification("notifications/initialized")
        tools_result = client.request("tools/list", {}, timeout)
        tool_names = [
            tool.get("name")
            for tool in tools_result.get("tools", [])
            if isinstance(tool, dict)
        ]
        tool_name = tool_for_model(model)
        if tool_name not in tool_names:
            return (
                None,
                f"model {model!r} maps to MCP tool {tool_name!r}, but server exposes: "
                f"{', '.join(str(name) for name in tool_names) or '(none)'}",
            )
        call_args = {
            "input_data": str(input_path),
            "output_mode": output_mode,
            "file_type": file_type,
            "return_images": bool(images_dir),
            "runtime_params": runtime_params,
        }
        call_result = client.request(
            "tools/call",
            {"name": tool_name, "arguments": call_args},
            timeout,
        )
        content = call_result.get("content") or []
        text_parts: list[str] = []
        image_items: list[tuple[str, str]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                text_parts.append(str(item.get("text") or ""))
            elif item.get("type") == "image":
                data = item.get("data")
                mime = str(item.get("mimeType") or "image/png")
                if isinstance(data, str) and data:
                    image_items.append((data, mime))
        text = "\n".join(part for part in text_parts if part).strip()
        if call_result.get("isError"):
            detail = text or "unknown tool error"
            stderr = client.stderr_text().strip()
            if stderr and stderr not in detail:
                detail = f"{detail} | {stderr}"
            return None, detail
        if not text:
            text = "(no text returned)"
        if images_dir is not None and image_items:
            images_dir.mkdir(parents=True, exist_ok=True)
            saved = 0
            for data, mime in image_items:
                ext = ".jpg" if "jpeg" in mime else ".png"
                target = images_dir / f"{input_path.stem}-image-{saved + 1}{ext}"
                target.write_bytes(base64.b64decode(data))
                saved += 1
            if saved:
                text += f"\n\nSaved {saved} image(s) to {images_dir}"
        return text, None
    except Exception as exc:  # noqa: BLE001
        stderr = ""
        if client is not None:
            stderr = client.stderr_text().strip()
        message = str(exc)
        if stderr and stderr not in message:
            message = f"{message} | {stderr}"
        return None, message
    finally:
        if client is not None:
            client.close()
        try:
            stderr_file.close()
        except Exception:
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="PaddleOCR MCP stdio client with automatic model fallback."
    )
    parser.add_argument("input_path", help="Absolute or relative path to an image/PDF.")
    parser.add_argument(
        "--model",
        default=os.getenv("PADDLEOCR_MCP_MODEL", "PaddleOCR-VL-1.8"),
        help=(
            "Starting model, comma-separated chain, or 'auto' "
            "(default: PADDLEOCR_MCP_MODEL or PaddleOCR-VL-1.8; "
            "automatic fallback order is PaddleOCR-VL-1.8 -> PP-OCRv6 -> PP-StructureV3)."
        ),
    )
    parser.add_argument(
        "--source",
        default=os.getenv("PADDLEOCR_MCP_PPOCR_SOURCE", "aistudio"),
        choices=["local", "aistudio", "qianfan", "self_hosted"],
        help="Inference provider (default: PADDLEOCR_MCP_PPOCR_SOURCE or aistudio).",
    )
    parser.add_argument(
        "--output-mode", choices=["simple", "detailed"], default="simple"
    )
    parser.add_argument("--file-type", choices=["image", "pdf"], default=None)
    parser.add_argument("--runtime-params", default=None, help="JSON object string.")
    parser.add_argument("--output", "-o", default=None, help="Write text result here.")
    parser.add_argument(
        "--images-dir", default=None, help="Save returned images into this directory."
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.getenv("PADDLEOCR_MCP_TIMEOUT", "600")),
    )
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_path = Path(args.input_path).expanduser()
    if not input_path.is_absolute():
        input_path = (Path.cwd() / input_path).resolve()
    else:
        input_path = input_path.resolve()
    if not input_path.is_file():
        print(f"Error: input file not found: {args.input_path}", file=sys.stderr)
        return 1

    file_type = args.file_type
    if file_type is None:
        file_type = "pdf" if input_path.suffix.lower() == ".pdf" else "image"

    runtime_params: dict[str, Any] = {}
    if args.runtime_params:
        try:
            parsed = json.loads(args.runtime_params)
            if not isinstance(parsed, dict):
                raise ValueError("must be a JSON object")
            runtime_params = parsed
        except Exception as exc:  # noqa: BLE001
            print(f"Error: invalid --runtime-params: {exc}", file=sys.stderr)
            return 2

    images_dir = Path(args.images_dir).expanduser().resolve() if args.images_dir else None
    chain = build_model_chain(args.model)
    state_file = _state_path()
    state = _load_state(state_file)

    try:
        max_retries = max(0, int(os.getenv("PADDLEOCR_MCP_MAX_RETRIES", "3")))
    except ValueError:
        max_retries = 3
    try:
        retry_base = max(0.0, float(os.getenv("PADDLEOCR_MCP_RETRY_BASE_SECONDS", "2")))
    except ValueError:
        retry_base = 2.0

    errors: list[str] = []

    for model in chain:
        entry = _model_state(state, model)
        if entry.get("quota_exhausted"):
            message = f"{model}: skipped (daily quota exhausted earlier today)"
            errors.append(message)
            if args.verbose:
                print(f"[paddleocr] {message}", file=sys.stderr)
            continue
        if entry.get("unsupported"):
            message = f"{model}: skipped (unsupported by installed paddleocr-mcp today)"
            errors.append(message)
            if args.verbose:
                print(f"[paddleocr] {message}", file=sys.stderr)
            continue

        other_retries = 0
        attempt = 0
        while True:
            attempt += 1
            text, error = _call_once(
                model=model,
                source=args.source,
                input_path=input_path,
                file_type=file_type,
                output_mode=args.output_mode,
                runtime_params=runtime_params,
                images_dir=images_dir,
                timeout=args.timeout,
                verbose=args.verbose,
            )
            if error is None and text is not None:
                if args.output:
                    output_path = Path(args.output).expanduser()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_text(text + "\n", encoding="utf-8")
                if entry:
                    entry.pop("last_error", None)
                    _save_state(state_file, state)
                print(text)
                return 0

            error = error or "unknown error"
            kind = classify_error(error)
            if args.verbose:
                print(
                    f"[paddleocr] {model} attempt {attempt} failed ({kind}): {error[:300]}",
                    file=sys.stderr,
                )
            entry["last_error"] = error[:500]
            _save_state(state_file, state)

            if kind == "auth":
                print(
                    f"Error: PaddleOCR authentication failed: {error}",
                    file=sys.stderr,
                )
                return 2
            if kind == "invalid":
                print(f"Error: PaddleOCR input error: {error}", file=sys.stderr)
                return 2
            if kind == "quota":
                entry["quota_exhausted"] = True
                entry["quota_reason"] = error[:300]
                _save_state(state_file, state)
                errors.append(f"{model}: daily quota exhausted ({error[:160]})")
                print(
                    f"[paddleocr] {model} daily quota reached; switching to next model",
                    file=sys.stderr,
                )
                break
            if kind == "unsupported":
                entry["unsupported"] = True
                entry["unsupported_reason"] = error[:300]
                _save_state(state_file, state)
                errors.append(f"{model}: unsupported ({error[:160]})")
                print(
                    f"[paddleocr] {model} is not supported by the installed MCP server; switching",
                    file=sys.stderr,
                )
                break
            if kind == "busy":
                if attempt <= max_retries:
                    delay = min(retry_base * (2 ** (attempt - 1)), 30.0)
                    print(
                        f"[paddleocr] {model} busy/queue error; retry {attempt}/{max_retries} in {delay:g}s",
                        file=sys.stderr,
                    )
                    if delay > 0:
                        time.sleep(delay)
                    continue
                errors.append(
                    f"{model}: still busy after {attempt} attempts ({error[:160]})"
                )
                print(
                    f"[paddleocr] {model} still busy after retries; switching to next model",
                    file=sys.stderr,
                )
                break
            # other/unknown errors: retry once, then try the next model
            if other_retries < 1:
                other_retries += 1
                delay = min(retry_base, 10.0)
                if args.verbose:
                    print(
                        f"[paddleocr] {model} transient error; retrying once in {delay:g}s",
                        file=sys.stderr,
                    )
                if delay > 0:
                    time.sleep(delay)
                continue
            errors.append(f"{model}: {error[:200]}")
            print(
                f"[paddleocr] {model} failed; trying next model",
                file=sys.stderr,
            )
            break

    detail = "; ".join(errors) if errors else "no models were attempted"
    print(f"Error: all PaddleOCR models failed: {detail}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
