from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from sia.config import Settings
from sia.graph import build_graph, initial_state, pending_interrupts
from sia.models import FakeClient
from sia.schemas import Draft, ProposedAction, Ticket, TriageResult

TICKET = Ticket(id="T-1", text="I was charged twice, please refund 79 EUR.")


def _client(risk: str, action: ProposedAction) -> FakeClient:
    return FakeClient(
        {
            "TriageResult": [TriageResult(intent="refund_request", risk=risk, reason="test")],  # type: ignore[arg-type]
            "Draft": [Draft(reply="We'll look into it.", action=action)],
        }
    )


def _run(client: FakeClient, settings: Settings | None = None) -> tuple[Any, dict[str, Any]]:
    graph = build_graph(client, settings or Settings(), checkpointer=InMemorySaver())
    config: dict[str, Any] = {"configurable": {"thread_id": "test"}}
    graph.invoke(initial_state(TICKET, "test"), config)
    return graph, config


def test_low_risk_ticket_finishes_without_approval() -> None:
    graph, config = _run(_client("low", ProposedAction(type="none")))
    state = graph.get_state(config).values
    assert pending_interrupts(graph, config) == []
    assert state["status"] == "done"
    assert [s["agent"] for s in state["history"]] == ["triage", "resolver"]


def test_large_refund_waits_for_human_then_finishes_on_approve() -> None:
    graph, config = _run(_client("low", ProposedAction(type="refund", amount_eur=79)))

    pending = pending_interrupts(graph, config)
    assert len(pending) == 1
    assert pending[0]["risk"] == "high"  # policy raised it, triage said low

    graph.invoke(Command(resume={"decision": "approve", "comment": ""}), config)
    state = graph.get_state(config).values
    assert state["status"] == "done"
    assert state["approval"]["decision"] == "approve"


def test_rejection_feeds_comment_back_and_escalates_after_max_attempts() -> None:
    client = _client("high", ProposedAction(type="refund", amount_eur=79))
    graph, config = _run(client, Settings(max_resolver_attempts=2))

    graph.invoke(
        Command(resume={"decision": "reject", "comment": "Check the invoice first"}), config
    )
    assert pending_interrupts(graph, config), "second draft should need approval again"
    second_resolver_prompt = [p for name, p in client.calls if name == "Draft"][-1]
    assert "Check the invoice first" in second_resolver_prompt

    graph.invoke(Command(resume={"decision": "reject", "comment": "Still wrong"}), config)
    state = graph.get_state(config).values
    assert state["status"] == "escalated"
    assert state["escalation_reason"] == "resolver attempts exhausted"


def test_step_budget_escalates() -> None:
    graph, config = _run(_client("low", ProposedAction(type="none")), Settings(max_steps=1))
    state = graph.get_state(config).values
    assert state["status"] == "escalated"
    assert state["escalation_reason"] == "step budget exceeded"
