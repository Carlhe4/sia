from sia.policy import assess_risk
from sia.schemas import ProposedAction

LIMIT = 50.0


def test_reply_only_stays_low() -> None:
    assert assess_risk("low", ProposedAction(type="none"), LIMIT) == "low"


def test_small_refund_stays_low() -> None:
    assert assess_risk("low", ProposedAction(type="refund", amount_eur=20), LIMIT) == "low"


def test_large_refund_is_high() -> None:
    assert assess_risk("low", ProposedAction(type="refund", amount_eur=79), LIMIT) == "high"


def test_refund_without_amount_is_high() -> None:
    assert assess_risk("low", ProposedAction(type="refund"), LIMIT) == "high"


def test_account_change_is_high() -> None:
    assert assess_risk("low", ProposedAction(type="account_change"), LIMIT) == "high"


def test_rules_never_lower_triage_risk() -> None:
    assert assess_risk("high", ProposedAction(type="none"), LIMIT) == "high"
