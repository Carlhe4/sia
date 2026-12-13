"""Typed inputs and agent outputs. Agents must return these, or the step fails loudly."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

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
        default=None, description="Refund amount in EUR, only for refunds."
    )
    details: str = Field(default="", description="What exactly would be changed or refunded.")


class Draft(BaseModel):
    reply: str = Field(description="The reply to send to the customer.")
    action: ProposedAction
