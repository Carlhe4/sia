"""The orchestration graph.

Every pattern shares the same frame: Supervisor -> Triage -> (draft) -> policy -> human
approval -> done. Only the "draft" part changes with `Settings.pattern` (spec 004):

    single     Resolver writes one draft
    verifier   Resolver -> Verifier; a failed review sends feedback back once
    best_of_n  N Resolver drafts in parallel (Send fan-out) -> Selector picks one
    reviewers  Resolver -> 3 parallel specialist reviewers -> merged verdict; fail sends back once

The supervisor is deterministic on purpose: routing, budgets and loop limits are rules
you can test, not something a model can talk its way around.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from sia.config import DEFAULT_SETTINGS, Settings
from sia.models import Generation, ModelClient
from sia.policy import assess_risk
from sia.prompts import active_version, load_prompt
from sia.schemas import Draft, ReviewResult, Risk, SelectorResult, Ticket, TriageResult

Route = Literal["triage", "resolver", "human_approval", "finalize", "escalate"]
REVIEWERS = ("reviewer_promise", "reviewer_tone", "reviewer_action")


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


class Candidate(TypedDict):
    round: int
    index: int
    draft: dict[str, Any]


class Review(TypedDict):
    round: int
    reviewer: str
    passed: bool
    issues: list[str]


class TicketState(TypedDict, total=False):
    run_id: str
    ticket: dict[str, Any]
    intent: str | None
    risk: str | None
    draft: dict[str, Any] | None
    approval: Approval | None
    feedback: list[str]  # from humans who rejected a draft
    review_feedback: list[str]  # from the verifier / reviewers
    resolver_attempts: int
    human_rejections: int
    auto_revisions: int
    draft_round: int  # increments with every new draft; tags candidates and reviews
    candidates: Annotated[list[Candidate], operator.add]
    reviews: Annotated[list[Review], operator.add]
    candidate_index: int  # only set in the payload of a best_of_n fan-out branch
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
        "review_feedback": [],
        "resolver_attempts": 0,
        "human_rejections": 0,
        "auto_revisions": 0,
        "draft_round": 0,
        "candidates": [],
        "reviews": [],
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
        if state.get("human_rejections", 0) >= settings.max_resolver_attempts:
            return "escalate", "resolver attempts exhausted"
        return "resolver", ""
    if state.get("risk") == "high":
        approval = state.get("approval")
        if approval is None:
            return "human_approval", ""
        if approval["decision"] == "approve":
            return "finalize", ""
    return "finalize", ""


def _record(agent: str, gen: Generation[Any], summary: str, prompt_agent: str = "") -> StepRecord:
    return {
        "agent": agent,
        "model": gen.model,
        "prompt_version": active_version(prompt_agent or agent),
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


def _resolver_prompt(state: TicketState) -> str:
    prompt = _ticket_prompt(state) + f"\n\nTriage intent: {state.get('intent')}"
    feedback = [*state.get("feedback", []), *state.get("review_feedback", [])]
    if feedback:
        prompt += "\n\nReviewer feedback on earlier drafts:\n" + "\n".join(
            f"- {item}" for item in feedback
        )
    return prompt


def _review_prompt(state: TicketState) -> str:
    draft = Draft.model_validate(state["draft"])
    return (
        _ticket_prompt(state)
        + f"\n\nTriage intent: {state.get('intent')}"
        + f"\n\n<draft_reply>\n{draft.reply}\n</draft_reply>"
        + f"\n<proposed_action>{draft.action.model_dump_json()}</proposed_action>"
    )


def build_graph(
    model: ModelClient,
    settings: Settings = DEFAULT_SETTINGS,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> Any:
    pattern = settings.pattern

    def triage_risk(state: TicketState) -> Risk:
        return "high" if state.get("risk") == "high" else "low"

    def adopt_draft(state: TicketState, draft: Draft) -> dict[str, Any]:
        """State update for a new draft: policy decides the final risk."""
        risk = assess_risk(triage_risk(state), draft.action, settings.refund_auto_limit_eur)
        return {
            "draft": draft.model_dump(),
            "risk": risk,
            "approval": None,
            "resolver_attempts": state.get("resolver_attempts", 0) + 1,
            "draft_round": state.get("draft_round", 0) + 1,
        }

    # --- shared nodes -------------------------------------------------------------------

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
        gen = model.generate(
            system=load_prompt("resolver"),
            prompt=_resolver_prompt(state),
            schema=Draft,
            alias=settings.agent_models["resolver"],
        )
        update = adopt_draft(state, gen.output)
        update["history"] = [
            _record("resolver", gen, f"action={gen.output.action.type}, risk={update['risk']}")
        ]
        return update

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
            "human_rejections": state.get("human_rejections", 0) + 1,
        }

    def finalize(state: TicketState) -> dict[str, Any]:
        return {"status": "done"}

    def escalate(state: TicketState) -> dict[str, Any]:
        return {"status": "escalated"}

    def after_review(state: TicketState, passed: bool, issues: list[str]) -> dict[str, Any]:
        """Shared decision for verifier and reviewers."""
        if passed:
            return {}
        if state.get("auto_revisions", 0) < settings.max_auto_revisions:
            # Send it back once, with the reviewers' feedback.
            return {
                "draft": None,
                "review_feedback": [*state.get("review_feedback", []), *issues],
                "auto_revisions": state.get("auto_revisions", 0) + 1,
            }
        # Out of revisions: keep the draft, but a human must look at it.
        return {"risk": "high"}

    # --- verifier ---------------------------------------------------------------------

    def verifier(state: TicketState) -> dict[str, Any]:
        gen = model.generate(
            system=load_prompt("verifier"),
            prompt=_review_prompt(state),
            schema=ReviewResult,
            alias=settings.agent_models["verifier"],
        )
        result = gen.output
        update = after_review(state, result.passed, result.issues)
        verdict = "pass" if result.passed else f"fail: {'; '.join(result.issues)[:120]}"
        update["history"] = [_record("verifier", gen, verdict)]
        return update

    # --- best of n --------------------------------------------------------------------

    def candidate(state: TicketState) -> dict[str, Any]:
        index = state.get("candidate_index", 0)
        gen = model.generate(
            system=load_prompt("resolver"),
            prompt=_resolver_prompt(state),
            schema=Draft,
            alias=settings.agent_models["resolver"],
        )
        return {
            "candidates": [
                {
                    "round": state.get("draft_round", 0) + 1,
                    "index": index,
                    "draft": gen.output.model_dump(),
                }
            ],
            "history": [
                _record(
                    f"resolver#{index}",
                    gen,
                    f"candidate action={gen.output.action.type}",
                    prompt_agent="resolver",
                )
            ],
        }

    def selector(state: TicketState) -> dict[str, Any]:
        current = state.get("draft_round", 0) + 1
        pool = sorted(
            (c for c in state.get("candidates", []) if c["round"] == current),
            key=lambda c: c["index"],
        )
        listing = "\n\n".join(
            f"<draft index='{i}'>\n{Draft.model_validate(c['draft']).reply}\n"
            f"<proposed_action>{Draft.model_validate(c['draft']).action.model_dump_json()}"
            f"</proposed_action>\n</draft>"
            for i, c in enumerate(pool)
        )
        gen = model.generate(
            system=load_prompt("selector"),
            prompt=_ticket_prompt(state) + "\n\n" + listing,
            schema=SelectorResult,
            alias=settings.agent_models["selector"],
        )
        best = min(gen.output.best_index, len(pool) - 1)
        update = adopt_draft(state, Draft.model_validate(pool[best]["draft"]))
        update["history"] = [
            _record("selector", gen, f"picked {best} of {len(pool)}: {gen.output.reason}"[:160])
        ]
        return update

    # --- team of reviewers ------------------------------------------------------------

    def make_reviewer(name: str) -> Any:
        def review(state: TicketState) -> dict[str, Any]:
            gen = model.generate(
                system=load_prompt(name),
                prompt=_review_prompt(state),
                schema=ReviewResult,
                alias=settings.agent_models[name],
            )
            result = gen.output
            verdict = "pass" if result.passed else f"fail: {'; '.join(result.issues)[:100]}"
            return {
                "reviews": [
                    {
                        "round": state.get("draft_round", 0),
                        "reviewer": name,
                        "passed": result.passed,
                        "issues": result.issues,
                    }
                ],
                "history": [_record(name, gen, verdict)],
            }

        return review

    def merge_reviews(state: TicketState) -> dict[str, Any]:
        current = [r for r in state.get("reviews", []) if r["round"] == state.get("draft_round")]
        failed = [r for r in current if not r["passed"]]
        issues = [
            f"{r['reviewer'].removeprefix('reviewer_')}: {i}" for r in failed for i in r["issues"]
        ]
        return after_review(state, not failed, issues or ["A reviewer rejected the draft."])

    # --- wiring -----------------------------------------------------------------------

    builder = StateGraph(TicketState)
    builder.add_node("supervisor", supervisor)
    builder.add_node("triage", triage)
    builder.add_node("human_approval", human_approval)
    builder.add_node("finalize", finalize)
    builder.add_node("escalate", escalate)
    builder.add_edge(START, "supervisor")
    builder.add_edge("triage", "supervisor")
    builder.add_edge("human_approval", "supervisor")
    builder.add_edge("finalize", END)
    builder.add_edge("escalate", END)

    destinations: list[str] = ["triage", "human_approval", "finalize", "escalate"]

    if pattern == "best_of_n":
        builder.add_node("candidate", candidate)
        builder.add_node("selector", selector)
        builder.add_edge("candidate", "selector")
        builder.add_edge("selector", "supervisor")
        destinations.append("candidate")

        def dispatch(state: TicketState) -> Any:
            if state["next"] != "resolver":
                return state["next"]
            # Fan-out: one branch per candidate, all running in parallel.
            return [
                Send("candidate", {**state, "candidate_index": i})
                for i in range(settings.best_of_n)
            ]

        builder.add_conditional_edges("supervisor", dispatch, destinations)
    else:
        builder.add_node("resolver", resolver)
        destinations.append("resolver")
        builder.add_conditional_edges("supervisor", lambda state: state["next"], destinations)

        if pattern == "single":
            builder.add_edge("resolver", "supervisor")
        elif pattern == "verifier":
            builder.add_node("verifier", verifier)
            builder.add_edge("resolver", "verifier")
            builder.add_edge("verifier", "supervisor")
        elif pattern == "reviewers":
            for name in REVIEWERS:
                builder.add_node(name, make_reviewer(name))
                builder.add_edge("resolver", name)  # all three run in parallel
            builder.add_node("merge_reviews", merge_reviews)
            builder.add_edge(list(REVIEWERS), "merge_reviews")  # waits for all three
            builder.add_edge("merge_reviews", "supervisor")
        else:  # pragma: no cover - Settings validates the pattern
            raise ValueError(f"Unknown pattern {pattern!r}")

    return builder.compile(checkpointer=checkpointer)


def pending_interrupts(graph: Any, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Payloads of interrupts waiting for a human, if any."""
    snapshot = graph.get_state(config)
    return [intr.value for task in snapshot.tasks for intr in task.interrupts]
