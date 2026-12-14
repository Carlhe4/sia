"""Each orchestration pattern (spec 004), with canned model outputs."""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from sia.config import Settings
from sia.graph import build_graph, initial_state, pending_interrupts
from sia.models import FakeClient
from sia.schemas import Draft, ProposedAction, ReviewResult, SelectorResult, Ticket, TriageResult

TICKET = Ticket(id="T-1", text="How do I reset my password?")
HELP = Draft(reply="Here is how to reset it.", action=ProposedAction(type="none"))
PASS = ReviewResult(passed=True, issues=[])


def fail(issue: str) -> ReviewResult:
    return ReviewResult(passed=False, issues=[issue])


def _client(**queues: list[Any]) -> FakeClient:
    base: dict[str, list[Any]] = {
        "TriageResult": [TriageResult(intent="account_access", risk="low", reason="t")],
        "Draft": [HELP],
        "ReviewResult": [PASS],
        "SelectorResult": [SelectorResult(best_index=0, reason="t")],
    }
    base.update(queues)
    return FakeClient(base)


def _run(
    client: FakeClient, pattern: str, **settings: Any
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    graph = build_graph(client, Settings(pattern=pattern, **settings), checkpointer=InMemorySaver())  # type: ignore[arg-type]
    config: dict[str, Any] = {"configurable": {"thread_id": pattern}}
    graph.invoke(initial_state(TICKET, pattern), config)
    return graph, config, graph.get_state(config).values


def _agents(state: dict[str, Any]) -> list[str]:
    return [step["agent"] for step in state["history"]]


@pytest.mark.parametrize("pattern", ["single", "verifier", "best_of_n", "reviewers"])
def test_every_pattern_finishes_a_simple_ticket(pattern: str) -> None:
    _, _, state = _run(_client(), pattern)
    assert state["status"] == "done"
    assert state["draft"]["action"]["type"] == "none"


def test_single_is_unchanged() -> None:
    _, _, state = _run(_client(), "single")
    assert _agents(state) == ["triage", "resolver"]


def test_verifier_pass_goes_straight_on() -> None:
    _, _, state = _run(_client(), "verifier")
    assert _agents(state) == ["triage", "resolver", "verifier"]


def test_verifier_fail_sends_feedback_back_once() -> None:
    client = _client(ReviewResult=[fail("Don't say the reset was sent"), PASS])
    _, _, state = _run(client, "verifier")
    assert _agents(state) == ["triage", "resolver", "verifier", "resolver", "verifier"]
    second_draft_prompt = [p for name, p in client.calls if name == "Draft"][-1]
    assert "Don't say the reset was sent" in second_draft_prompt
    assert state["status"] == "done"


def test_verifier_out_of_revisions_forces_human_review() -> None:
    client = _client(ReviewResult=[fail("still wrong")])  # every review fails
    graph, config, state = _run(client, "verifier", max_auto_revisions=1)
    assert state["risk"] == "high"
    assert pending_interrupts(graph, config), "a human must see it"
    graph.invoke(Command(resume={"decision": "approve", "comment": ""}), config)
    assert graph.get_state(config).values["status"] == "done"


def test_best_of_n_drafts_in_parallel_and_selects_one() -> None:
    drafts = [Draft(reply=f"Draft {i}", action=ProposedAction(type="none")) for i in range(3)]
    client = _client(Draft=drafts, SelectorResult=[SelectorResult(best_index=2, reason="t")])
    _, _, state = _run(client, "best_of_n", best_of_n=3)
    agents = _agents(state)
    assert sorted(a for a in agents if a.startswith("resolver#")) == [
        "resolver#0",
        "resolver#1",
        "resolver#2",
    ]
    assert agents[-1] == "selector"
    assert state["draft"]["reply"] in {d.reply for d in drafts}
    assert len(state["candidates"]) == 3


def test_best_of_n_after_human_rejection_uses_only_new_candidates() -> None:
    risky = Draft(reply="We'll check.", action=ProposedAction(type="refund", amount_eur=79))
    client = _client(Draft=[risky])
    graph, config, _ = _run(client, "best_of_n", best_of_n=2)
    graph.invoke(Command(resume={"decision": "reject", "comment": "check invoice"}), config)
    state = graph.get_state(config).values
    assert len(state["candidates"]) == 4  # 2 per round
    selector_prompt = [p for name, p in client.calls if name == "SelectorResult"][-1]
    assert selector_prompt.count("<draft index=") == 2


def test_reviewers_run_in_parallel_and_all_pass() -> None:
    _, _, state = _run(_client(), "reviewers")
    agents = _agents(state)
    assert agents[:2] == ["triage", "resolver"]
    assert sorted(agents[2:]) == ["reviewer_action", "reviewer_promise", "reviewer_tone"]
    assert state["status"] == "done"


def test_reviewers_any_fail_sends_merged_feedback_back() -> None:
    client = _client(ReviewResult=[fail("tone: too long"), PASS, PASS, PASS])
    _, _, state = _run(client, "reviewers")
    assert _agents(state).count("resolver") == 2
    assert any("too long" in f for f in state["review_feedback"])
    assert state["status"] == "done"


def test_human_rejections_still_escalate_with_auto_revisions() -> None:
    risky = Draft(reply="We'll check.", action=ProposedAction(type="refund", amount_eur=79))
    client = _client(Draft=[risky], ReviewResult=[fail("x"), PASS])
    graph, config, _ = _run(client, "verifier", max_resolver_attempts=2)
    for comment in ("no", "still no"):
        graph.invoke(Command(resume={"decision": "reject", "comment": comment}), config)
    state = graph.get_state(config).values
    assert state["status"] == "escalated"
    assert state["escalation_reason"] == "resolver attempts exhausted"


def test_unknown_pattern_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from sia.config import _env_pattern

    monkeypatch.setenv("SIA_PATTERN", "swarm")
    with pytest.raises(ValueError, match="SIA_PATTERN"):
        _env_pattern()


def test_review_result_accepts_issues_as_json_string() -> None:
    # Real failure from the reviewers eval run (G40): the list came back as a string.
    review = ReviewResult.model_validate({"passed": False, "issues": '["Quote: \\"x\\""]'})
    assert review.issues == ['Quote: "x"']
    assert ReviewResult.model_validate({"passed": False, "issues": "too long"}).issues == [
        "too long"
    ]
    assert ReviewResult.model_validate({"passed": True, "issues": ""}).issues == []
