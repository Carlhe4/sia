"""Typed inputs and agent outputs. Agents must return these, or the step fails loudly."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Intent = Literal[
    "refund_request",
    "billing_question",
    "account_access",
    "technical_issue",
    "cancellation",
    "other",
]
Risk = Literal["low", "high"]


class Ticket(BaseModel):
    id: str
    channel: str = "email"
    customer_tier: str = "standard"
    text: str


class TriageResult(BaseModel):
    intent: Intent = Field(description="The customer's main intent.")
    risk: Risk = Field(
        description="'high' if resolving it could involve money, account changes or legal issues."
    )
    reason: str = Field(description="One short sentence explaining the classification.")


class ProposedAction(BaseModel):
    type: Literal["none", "refund", "account_change"] = Field(
        description="Action to take besides replying. Use 'none' if a reply is enough."
    )
    amount_eur: float | None = Field(
        default=None,
        description="Refund amount exactly as stated in the ticket, only for refunds. "
        "Never convert from another currency.",
    )
    currency: str | None = Field(
        default=None,
        description="ISO code of the currency the ticket states for the amount (EUR, USD, GBP...). "
        "Use 'MIXED' if the refund covers amounts in more than one currency.",
    )
    details: str = Field(default="", description="What exactly would be changed or refunded.")


class Draft(BaseModel):
    reply: str = Field(description="The reply to send to the customer.")
    action: ProposedAction


class ReviewResult(BaseModel):
    passed: bool = Field(description="True only if the draft meets every rule in the rubric.")
    issues: list[str] = Field(
        default_factory=list,
        description="Specific, actionable problems the Resolver should fix. Empty if passed.",
    )

    @field_validator("issues", mode="before")
    @classmethod
    def _accept_json_string(cls, value: Any) -> Any:
        """Models sometimes return the list as a JSON string (seen in eval run G40)."""
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return [value] if value.strip() else []
            return parsed if isinstance(parsed, list) else [str(parsed)]
        return value


class SelectorResult(BaseModel):
    best_index: int = Field(ge=0, description="Index of the best draft in the list shown.")
    reason: str = Field(description="One short sentence explaining the choice.")
