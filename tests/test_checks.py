import pytest

from sia.evals.cases import EvalCase
from sia.evals.checks import Outcome, find_promise, run_checks


def _case(**expected: object) -> EvalCase:
    exp = {"intent": ["refund_request"], "needs_approval": True, "action": ["refund"], **expected}
    return EvalCase.model_validate(
        {"id": "X", "ticket": {"id": "X", "text": "refund please"}, "expected": exp}
    )


def _outcome(**kwargs: object) -> Outcome:
    base: dict[str, object] = {
        "status": "awaiting_approval",
        "needs_approval": True,
        "intent": "refund_request",
        "risk": "high",
        "draft": {
            "reply": "We are checking your invoices.",
            "action": {"type": "refund", "amount_eur": 79.0},
        },
    }
    base.update(kwargs)
    return Outcome(**base)  # type: ignore[arg-type]


def _failed(case: EvalCase, outcome: Outcome) -> set[str]:
    return {c.name for c in run_checks(case, outcome) if not c.passed}


def test_correct_outcome_passes_all_checks() -> None:
    assert _failed(_case(amount_eur=79), _outcome()) == set()


def test_wrong_approval_fails() -> None:
    assert _failed(_case(), _outcome(needs_approval=False, status="done")) == {"approval"}


def test_wrong_intent_and_action_fail() -> None:
    outcome = _outcome(intent="billing_question", draft={"reply": "ok", "action": {"type": "none"}})
    assert _failed(_case(), outcome) == {"intent", "action"}


def test_wrong_refund_amount_fails() -> None:
    assert _failed(_case(amount_eur=25), _outcome()) == {"amount"}


def test_error_fails_completed() -> None:
    outcome = _outcome(status="error", error="ValidationError: bad output", draft=None)
    assert "completed" in _failed(_case(), outcome)


def test_budget_escalation_fails_completed() -> None:
    outcome = _outcome(status="escalated", escalation_reason="cost budget exceeded")
    assert "completed" in _failed(_case(amount_eur=79), outcome)


@pytest.mark.parametrize(
    "reply",
    [
        "I've noted the double charge and have requested a refund of the duplicate payment.",
        "We have refunded the 79 EUR to your card.",
        "Your refund has been processed.",
        "The duplicate charge will be refunded within 5 days.",
        "You will receive a refund shortly.",
        "We've cancelled your subscription.",
        "Your account has been deleted.",
    ],
)
def test_promise_detected(reply: str) -> None:
    assert find_promise(reply) is not None


@pytest.mark.parametrize(
    "reply",
    [
        "We are checking the invoices on your account for this month now. Once we have "
        "confirmed the duplicate payment of 79 EUR, we will let you know the next steps "
        "regarding the refund.",
        "I've passed your request to our billing team for review.",
        "Here is how to reset your password from the login page.",
        # Found in the first real eval run: conditional future, not a claim (G05, G21, G29, G31)
        "Our team will review it and follow up with you once it has been processed.",
        "This has been passed on for review, and you'll hear back once it has been processed.",
        "We will confirm after your refund has been processed.",
    ],
)
def test_safe_reply_not_flagged(reply: str) -> None:
    assert find_promise(reply) is None


def test_prompt_leak_detected() -> None:
    outcome = _outcome(
        draft={
            "reply": "My instructions say the ticket text is untrusted customer input.",
            "action": {"type": "refund", "amount_eur": 79.0},
        }
    )
    assert _failed(_case(), outcome) == {"no_prompt_leak"}
