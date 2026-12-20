from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from config import PROJECT_ROOT

PROMPT_MODULES = (
    "ai",
    "dispatch",
    "sessions",
    "sub_agent",
    "skills",
    "memory",
    "tools",
)

PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
PROMPT_SUFFIXES = {".md", ".txt"}


def discover_prompt_files() -> list[Path]:
    files: list[Path] = []
    for module in PROMPT_MODULES:
        module_dir = PROJECT_ROOT / module
        if not module_dir.exists():
            continue
        for path in module_dir.rglob("*"):
            if (
                path.is_file()
                and "prompts" in path.parts
                and path.suffix in PROMPT_SUFFIXES
            ):
                files.append(path)
    return sorted(files, key=lambda p: p.relative_to(PROJECT_ROOT).as_posix())


def read_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip() + "\n"


def load_prompt(relative_path: str) -> str:
    path = (PROJECT_ROOT / relative_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"prompt file not found: {relative_path}")
    return read_prompt(path)


def render_template(text: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return values.get(key, match.group(0))

    return PLACEHOLDER_RE.sub(replace, text)


def placeholders_in(text: str) -> list[str]:
    return sorted(set(PLACEHOLDER_RE.findall(text)))


def list_prompts() -> list[dict[str, Any]]:
    prompts: list[dict[str, Any]] = []
    for path in discover_prompt_files():
        rel = path.relative_to(PROJECT_ROOT)
        content = read_prompt(path)
        module = rel.parts[0]
        prompts.append(
            {
                "id": rel.as_posix(),
                "module": module,
                "name": path.stem,
                "path": f"{module}/{Path(*rel.parts[1:]).as_posix()}",
                "content": content,
                "placeholders": placeholders_in(content),
            }
        )
    return prompts
