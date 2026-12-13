"""The orchestration graph: Supervisor -> Triage -> Resolver -> (human approval) -> done.

The supervisor is deterministic on purpose: routing, budgets and loop limits are rules
you can test, not something a model can talk its way around.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from sia.config import DEFAULT_SETTINGS, Settings
from sia.models import Generation, ModelClient
from sia.policy import assess_risk
from sia.prompts import ACTIVE_VERSIONS, load_prompt
from sia.schemas import Draft, Risk, Ticket, TriageResult

Route = Literal["triage", "resolver", "human_approval", "finalize", "escalate"]


class StepRecord(TypedDict):
    agent: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_eur: float
    latency_ms: int
    summary: str


class Approval(TypedDict):
    decision: Literal["approve", "reject"]
    comment: str


class TicketState(TypedDict, total=False):
    run_id: str
    ticket: dict[str, Any]
    intent: str | None
    risk: str | None
    draft: dict[str, Any] | None
    approval: Approval | None
    feedback: list[str]
    resolver_attempts: int
    history: Annotated[list[StepRecord], operator.add]
    status: str
    escalation_reason: str
    next: Route


def initial_state(ticket: Ticket, run_id: str) -> TicketState:
    return {
        "run_id": run_id,
        "ticket": ticket.model_dump(),
        "intent": None,
        "risk": None,
        "draft": None,
        "approval": None,
        "feedback": [],
        "resolver_attempts": 0,
        "history": [],
        "status": "running",
    }


def total_cost(state: TicketState) -> float:
    return sum(step["cost_eur"] for step in state.get("history", []))


def route(state: TicketState, settings: Settings) -> tuple[Route, str]:
    """Decide the next node. Returns (next node, reason)."""
    if len(state.get("history", [])) >= settings.max_steps:
        return "escalate", "step budget exceeded"
    if total_cost(state) >= settings.max_cost_eur:
        return "escalate", "cost budget exceeded"
    if state.get("intent") is None:
        return "triage", ""
    if state.get("draft") is None:
        if state.get("resolver_attempts", 0) >= settings.max_resolver_attempts:
            return "escalate", "resolver attempts exhausted"
        return "resolver", ""
    if state.get("risk") == "high":
        approval = state.get("approval")
        if approval is None:
            return "human_approval", ""
        if approval["decision"] == "approve":
            return "finalize", ""
    return "finalize", ""


def _record(agent: str, gen: Generation[Any], summary: str) -> StepRecord:
    return {
        "agent": agent,
        "model": gen.model,
        "prompt_version": ACTIVE_VERSIONS.get(agent, "-"),
        "input_tokens": gen.input_tokens,
        "output_tokens": gen.output_tokens,
        "cost_eur": gen.cost_eur,
        "latency_ms": gen.latency_ms,
        "summary": summary,
    }


def _ticket_prompt(state: TicketState) -> str:
    ticket = Ticket.model_validate(state["ticket"])
    return (
        f"<ticket id='{ticket.id}' channel='{ticket.channel}' tier='{ticket.customer_tier}'>\n"
        f"{ticket.text}\n</ticket>"
    )


def build_graph(
    model: ModelClient,
    settings: Settings = DEFAULT_SETTINGS,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> Any:
    def supervisor(state: TicketState) -> dict[str, Any]:
        nxt, reason = route(state, settings)
        update: dict[str, Any] = {"next": nxt}
        if nxt == "escalate":
            update["escalation_reason"] = reason
        return update

    def triage(state: TicketState) -> dict[str, Any]:
        gen = model.generate(
            system=load_prompt("triage"),
            prompt=_ticket_prompt(state),
            schema=TriageResult,
            alias=settings.agent_models["triage"],
        )
        result = gen.output
        return {
            "intent": result.intent,
            "risk": result.risk,
            "history": [_record("triage", gen, f"{result.intent}/{result.risk}: {result.reason}")],
        }

    def resolver(state: TicketState) -> dict[str, Any]:
        prompt = _ticket_prompt(state) + f"\n\nTriage intent: {state.get('intent')}"
        feedback = state.get("feedback", [])
        if feedback:
            prompt += "\n\nReviewer feedback on earlier drafts:\n" + "\n".join(
                f"- {item}" for item in feedback
            )
        gen = model.generate(
            system=load_prompt("resolver"),
            prompt=prompt,
            schema=Draft,
            alias=settings.agent_models["resolver"],
        )
        draft = gen.output
        triage_risk: Risk = "high" if state.get("risk") == "high" else "low"
        risk = assess_risk(triage_risk, draft.action, settings.refund_auto_limit_eur)
        return {
            "draft": draft.model_dump(),
            "risk": risk,
            "approval": None,
            "resolver_attempts": state.get("resolver_attempts", 0) + 1,
            "history": [_record("resolver", gen, f"action={draft.action.type}, risk={risk}")],
        }

    def human_approval(state: TicketState) -> dict[str, Any]:
        answer = interrupt(
            {
                "run_id": state.get("run_id"),
                "risk": state.get("risk"),
                "draft": state.get("draft"),
                "question": "Approve this action? Answer approve/reject with a comment.",
            }
        )
        decision: Approval = {
            "decision": "approve" if answer.get("decision") == "approve" else "reject",
            "comment": str(answer.get("comment", "")),
        }
        if decision["decision"] == "approve":
            return {"approval": decision}
        comment = decision["comment"] or "Rejected by reviewer without comment."
        return {
            "approval": decision,
            "draft": None,
            "feedback": [*state.get("feedback", []), comment],
        }

    def finalize(state: TicketState) -> dict[str, Any]:
        return {"status": "done"}

    def escalate(state: TicketState) -> dict[str, Any]:
        return {"status": "escalated"}

    builder = StateGraph(TicketState)
    builder.add_node("supervisor", supervisor)
    builder.add_node("triage", triage)
    builder.add_node("resolver", resolver)
    builder.add_node("human_approval", human_approval)
    builder.add_node("finalize", finalize)
    builder.add_node("escalate", escalate)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        lambda state: state["next"],
        ["triage", "resolver", "human_approval", "finalize", "escalate"],
    )
    for node in ("triage", "resolver", "human_approval"):
        builder.add_edge(node, "supervisor")
    builder.add_edge("finalize", END)
    builder.add_edge("escalate", END)

    return builder.compile(checkpointer=checkpointer)


def pending_interrupts(graph: Any, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Payloads of interrupts waiting for a human, if any."""
    snapshot = graph.get_state(config)
    return [intr.value for task in snapshot.tasks for intr in task.interrupts]
