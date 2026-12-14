"""Versioned agent prompts. Each run records which version produced it.

The default version lives in DEFAULT_VERSIONS. Override per run with an environment
variable, e.g. SIA_PROMPT_TRIAGE=v2, to A/B test a new prompt in the eval suite.
"""

from __future__ import annotations

import os
from pathlib import Path

PROMPT_DIR = Path(__file__).parent

DEFAULT_VERSIONS: dict[str, str] = {
    "triage": "v2",
    "resolver": "v2",
    "verifier": "v1",
    "selector": "v1",
    "reviewer_promise": "v1",
    "reviewer_tone": "v1",
    "reviewer_action": "v1",
}


def active_version(agent: str) -> str:
    return os.getenv(f"SIA_PROMPT_{agent.upper()}", DEFAULT_VERSIONS[agent])


def active_versions() -> dict[str, str]:
    return {agent: active_version(agent) for agent in DEFAULT_VERSIONS}


def load_prompt(agent: str) -> str:
    return (PROMPT_DIR / f"{agent}.{active_version(agent)}.md").read_text(encoding="utf-8")
