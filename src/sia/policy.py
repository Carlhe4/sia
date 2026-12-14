"""Deterministic business rules. Code, not prompts, decides what counts as risky."""

from __future__ import annotations

from sia.schemas import ProposedAction, Risk


def assess_risk(triage_risk: Risk, action: ProposedAction, refund_auto_limit_eur: float) -> Risk:
    """Final risk for a draft. Rules can only raise risk, never lower what triage said."""
    if triage_risk == "high":
        return "high"
    if action.type == "account_change":
        return "high"
    if action.type == "refund" and (
        action.amount_eur is None
        or action.amount_eur > refund_auto_limit_eur
        or not _is_eur(action.currency)
    ):
        return "high"
    return "low"


def _is_eur(currency: str | None) -> bool:
    """Only an explicit EUR amount can be auto-approved. Missing currency counts as unknown."""
    return currency is not None and currency.strip().upper() in {"EUR", "€"}
