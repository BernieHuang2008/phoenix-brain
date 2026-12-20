from __future__ import annotations

from skills import registry


def catalog_text() -> str:
    return registry.catalog_text()


def load_skill(name: str, path: str | None = None) -> str:
    detail = registry.get_skill(name)
    if path:
        return registry.read_skill_file(name, path)
    lines = [
        f"# Skill: {detail.name}",
        f"Description: {detail.description or '(none)'}",
        f"When to use: {detail.when_to_use or '(not specified)'}",
        "",
        detail.body or "(no instructions)",
    ]
    if detail.scripts:
        lines.extend(
            [
                "",
                "Scripts (read-only at /skills/<name>/ inside your container):",
                *[f"- /skills/{detail.name}/scripts/{p}" for p in detail.scripts],
            ]
        )
    if detail.resources:
        lines.extend(
            [
                "",
                "Resources (read-only at /skills/<name>/ inside your container):",
                *[f"- /skills/{detail.name}/resources/{p}" for p in detail.resources],
            ]
        )
    lines.append("")
    lines.append(
        "Use load_skill(name, path) to read a script or resource file when needed. "
        "Install any missing OS packages inside your container with apt-get before running scripts."
    )
    return "\n".join(lines)[:24000]
