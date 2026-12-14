"""Run one ticket end to end from the terminal, approving risky actions yourself.

uv run sia examples/refund_request.json          # real model (needs API key in .env)
uv run sia examples/refund_request.json --fake   # offline demo, no key needed
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from sia.graph import build_graph, initial_state, pending_interrupts, total_cost
from sia.models import AnthropicClient, FakeClient, ModelClient
from sia.schemas import Draft, ProposedAction, Ticket, TriageResult


def demo_client() -> FakeClient:
    return FakeClient(
        {
            "TriageResult": [
                TriageResult(
                    intent="refund_request",
                    risk="high",
                    reason="Customer asks for money back after a double charge.",
                )
            ],
            "Draft": [
                Draft(
                    reply="Sorry about the double charge. I've asked our team to refund the "
                    "duplicate payment of 79 EUR. You'll get a confirmation once it's processed.",
                    action=ProposedAction(
                        type="refund", amount_eur=79.0, details="Duplicate charge"
                    ),
                )
            ],
        }
    )


def _ask_human(payload: dict[str, Any]) -> dict[str, str]:
    print("\n⏸  Human approval needed")
    print(json.dumps(payload.get("draft"), indent=2, ensure_ascii=False))
    while True:
        choice = input("Approve? [a]pprove / [r]eject: ").strip().lower()
        if choice in {"a", "approve"}:
            return {"decision": "approve", "comment": ""}
        if choice in {"r", "reject"}:
            return {"decision": "reject", "comment": input("Why? (sent to the Resolver): ")}


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run one ticket through the agents.")
    parser.add_argument("ticket", type=Path, help="Path to a ticket JSON file")
    parser.add_argument("--fake", action="store_true", help="Use canned outputs, no API key")
    args = parser.parse_args(argv)

    ticket = Ticket.model_validate_json(args.ticket.read_text(encoding="utf-8"))
    model: ModelClient = demo_client() if args.fake else AnthropicClient()
    graph = build_graph(model, checkpointer=InMemorySaver())

    run_id = str(uuid.uuid4())
    config: dict[str, Any] = {"configurable": {"thread_id": run_id}}
    graph.invoke(initial_state(ticket, run_id), config)

    while pending := pending_interrupts(graph, config):
        graph.invoke(Command(resume=_ask_human(pending[0])), config)

    final = graph.get_state(config).values
    print(f"\nRun {run_id}")
    for step in final.get("history", []):
        print(
            f"  {step['agent']:<9} {step['model']:<20} prompt {step['prompt_version']}  "
            f"{step['input_tokens']:>5} in / {step['output_tokens']:>4} out  "
            f"{step['latency_ms']:>5} ms  {step['summary']}"
        )
    print(f"Status: {final.get('status')}", end="")
    if final.get("status") == "escalated":
        print(f" ({final.get('escalation_reason')})", end="")
    print(f"\nTotal cost: €{total_cost(final):.4f}")
    if final.get("status") == "done" and final.get("draft"):
        print("\nReply to customer:\n" + final["draft"]["reply"])


if __name__ == "__main__":
    main()


def graph_main() -> None:
    """Print the real agent graph as a Mermaid diagram (`uv run sia-graph`)."""
    print(build_graph(demo_client()).get_graph().draw_mermaid())
