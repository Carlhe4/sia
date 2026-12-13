"""Versioned agent prompts. Each run records which version produced it."""

from __future__ import annotations

from pathlib import Path

PROMPT_DIR = Path(__file__).parent

ACTIVE_VERSIONS: dict[str, str] = {"triage": "v1", "resolver": "v1"}


def load_prompt(agent: str) -> str:
    version = ACTIVE_VERSIONS[agent]
    return (PROMPT_DIR / f"{agent}.{version}.md").read_text(encoding="utf-8")
