from __future__ import annotations

from pathlib import Path

SYSTEM_ROOTS = {
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/home",
    "/lib",
    "/lib64",
    "/media",
    "/mnt",
    "/opt",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/srv",
    "/sys",
    "/usr",
    "/var",
}


def is_whole_host_mount(host: str | None) -> bool:
    """True for whole-computer / system-root / home-directory mounts."""
    if not host:
        return False
    try:
        resolved = Path(host).expanduser().resolve()
    except OSError:
        return False
    if str(resolved) in SYSTEM_ROOTS:
        return True
    try:
        home = Path.home().resolve()
        if resolved == home:
            return True
    except OSError:
        pass
    return False
