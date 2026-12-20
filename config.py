from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


def _load_dotenv_local() -> None:
    path = PROJECT_ROOT / ".env.local"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv_local()

DATA_SUBDIRS = ("sessions", "expertise", "skills", "indexes", "tmp")


def data_dir() -> Path:
    raw = os.getenv("DATA_DIR", "./data")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def ensure_data_layout() -> Path:
    base = data_dir()
    for name in DATA_SUBDIRS:
        (base / name).mkdir(parents=True, exist_ok=True)
    return base


def bind_host() -> str:
    raw = os.getenv("BIND_HOST") or os.getenv("HOSTNAME") or "127.0.0.1"
    raw = raw.strip()
    if raw in ("127.0.0.1", "0.0.0.0", "localhost") or raw.replace(".", "").isdigit():
        return raw
    return "127.0.0.1"


def bind_port() -> int:
    try:
        return int(os.getenv("PORT", "3456"))
    except ValueError:
        return 3456


def access_key() -> str:
    return os.getenv("ACCESS_KEY", "").strip()


def credential_secret() -> str:
    return os.getenv("CREDENTIAL_SECRET", "").strip()


def cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://127.0.0.1:5173"]


def agent_timeout_seconds() -> float:
    try:
        return max(10.0, float(os.getenv("AGENT_TIMEOUT_SECONDS", "1800")))
    except ValueError:
        return 1800.0


def container_cleanup_on_exit() -> bool:
    raw = os.getenv("CONTAINER_CLEANUP", "on_exit").strip().lower()
    return raw not in ("keep", "0", "false", "no")


def host_access_unrestricted() -> bool:
    raw = os.getenv("RESTRICT_HOST_ACCESS", "").strip().lower()
    return raw not in ("1", "true", "yes", "on")


def allowed_mount_roots() -> list[Path] | None:
    """Return None when unrestricted; otherwise a list of allowed host roots."""
    extra_raw = os.getenv("ALLOWED_MOUNT_ROOTS", "").strip()
    if not extra_raw or extra_raw.lower() in ("*", "all", "any"):
        return None
    roots = [data_dir()]
    for item in extra_raw.split(":"):
        item = item.strip()
        if not item:
            continue
        roots.append(Path(item).expanduser().resolve())
    return roots
