"""Runtime settings: which model each agent uses, prices and safety limits.

Every agent asks for a model *alias* ("small", "large"), never a concrete model id.
Swapping models is a config change here, and later it goes through the eval gate.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model_id: str
    # Prices in EUR per million tokens. Fill these in from the provider's official
    # pricing page. They are 0.0 until you do, so cost shows as 0 but tokens still count.
    eur_per_mtok_in: float = 0.0
    eur_per_mtok_out: float = 0.0

    def cost_eur(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.eur_per_mtok_in + output_tokens * self.eur_per_mtok_out
        ) / 1_000_000


def _env_float(name: str) -> float:
    return float(os.getenv(name, "0") or 0)


def default_models() -> dict[str, ModelSpec]:
    return {
        "small": ModelSpec(
            provider="anthropic",
            model_id=os.getenv("SIA_MODEL_SMALL", "claude-haiku-5-5"),
            eur_per_mtok_in=_env_float("SIA_PRICE_SMALL_IN"),
            eur_per_mtok_out=_env_float("SIA_PRICE_SMALL_OUT"),
        ),
        "large": ModelSpec(
            provider="anthropic",
            model_id=os.getenv("SIA_MODEL_LARGE", "claude-sonnet-5-5"),
            eur_per_mtok_in=_env_float("SIA_PRICE_LARGE_IN"),
            eur_per_mtok_out=_env_float("SIA_PRICE_LARGE_OUT"),
        ),
    }


Pattern = Literal["single", "verifier", "best_of_n", "reviewers"]
PATTERNS: tuple[str, ...] = ("single", "verifier", "best_of_n", "reviewers")


def _env_pattern() -> Pattern:
    value = os.getenv("SIA_PATTERN", "single")
    if value not in PATTERNS:
        raise ValueError(f"SIA_PATTERN must be one of {PATTERNS}, got {value!r}")
    return value  # type: ignore[return-value]


@dataclass(frozen=True)
class Settings:
    # Which model alias each agent uses. The cascade (cheap -> strong) comes in a later milestone.
    agent_models: dict[str, str] = field(
        default_factory=lambda: {
            "triage": "small",
            "resolver": "small",
            "verifier": "small",
            "selector": "small",
            "reviewer_promise": "small",
            "reviewer_tone": "small",
            "reviewer_action": "small",
        }
    )
    # Orchestration pattern between triage and approval (spec 004). Env: SIA_PATTERN.
    pattern: Pattern = field(default_factory=_env_pattern)
    best_of_n: int = 3
    max_auto_revisions: int = 1  # verifier/reviewers may send a draft back this many times
    max_steps: int = 20
    max_cost_eur: float = 0.50
    max_resolver_attempts: int = 2  # human rejections before escalating
    refund_auto_limit_eur: float = 50.0


DEFAULT_SETTINGS = Settings()
