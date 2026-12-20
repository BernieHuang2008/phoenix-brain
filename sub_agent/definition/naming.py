from __future__ import annotations

import re

DOMAIN_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
PROJECT_RE = re.compile(r"^P_[a-z][a-z0-9_]*$")


def classify_expertise_name(name: str) -> str:
    if PROJECT_RE.fullmatch(name):
        return "project"
    if DOMAIN_RE.fullmatch(name):
        return "domain"
    raise ValueError(
        "invalid expertise name: use lowercase slug for domain (e.g. 'bluetooth') "
        "or 'P_<project>' for project expertise"
    )


def validate_expertise_name(name: str) -> str:
    classify_expertise_name(name)
    return name


def agent_display_name(expert_name: str | None, agent_id: str) -> str:
    short = agent_id[:6]
    if expert_name:
        return f"{expert_name}/{short}"
    return short.upper()
