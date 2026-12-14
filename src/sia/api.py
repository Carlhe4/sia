"""HTTP API around the agent graph.

    uv run sia-api                      # real model, needs ANTHROPIC_API_KEY and SIA_API_KEY
    SIA_FAKE_MODEL=1 uv run sia-api     # canned answers, no model key needed

Every endpoint except /health requires the header `X-API-Key: <SIA_API_KEY>`.
If SIA_API_KEY is not set, protected endpoints refuse all requests (fail closed).

Run state lives in memory: pending approvals are lost when the process restarts.
A persistent checkpointer replaces this in a later milestone.
"""

from __future__ import annotations

import hmac
import os
import threading
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from sia import __version__
from sia.config import DEFAULT_SETTINGS, Settings
from sia.graph import build_graph, initial_state, pending_interrupts, total_cost
from sia.models import ModelClient
from sia.schemas import Ticket


class StepView(BaseModel):
    agent: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_eur: float
    latency_ms: int
    summary: str


class RunView(BaseModel):
    run_id: str
    ticket_id: str
    created_at: str
    status: Literal["awaiting_approval", "done", "escalated", "running", "unknown"]
    intent: str | None = None
    risk: str | None = None
    draft: dict[str, Any] | None = None
    escalation_reason: str | None = None
    steps: list[StepView] = Field(default_factory=list)
    cost_eur: float = 0.0


class RejectRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)


class _Runs:
    """Thread-safe registry of runs started by this process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._meta: dict[str, dict[str, str]] = {}
        self._run_locks: dict[str, threading.Lock] = {}

    def add(self, run_id: str, ticket_id: str) -> None:
        with self._lock:
            self._meta[run_id] = {
                "ticket_id": ticket_id,
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            self._run_locks[run_id] = threading.Lock()

    def get(self, run_id: str) -> dict[str, str] | None:
        with self._lock:
            return self._meta.get(run_id)

    def lock_for(self, run_id: str) -> threading.Lock:
        with self._lock:
            return self._run_locks[run_id]

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._meta)


def _default_model() -> ModelClient:
    if os.getenv("SIA_FAKE_MODEL") == "1":
        from sia.cli import demo_client

        return demo_client()
    from sia.models import AnthropicClient

    return AnthropicClient()


def create_app(model: ModelClient | None = None, settings: Settings = DEFAULT_SETTINGS) -> FastAPI:
    app = FastAPI(title="SIA — Self-Improving Agents", version=__version__)
    graph = build_graph(model or _default_model(), settings, checkpointer=InMemorySaver())
    runs = _Runs()

    def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        expected = os.getenv("SIA_API_KEY", "")
        if not expected or not x_api_key or not hmac.compare_digest(x_api_key, expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key")

    auth = [Depends(require_api_key)]

    def config(run_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": run_id}}

    def view(run_id: str) -> RunView:
        meta = runs.get(run_id)
        if meta is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        values = dict(graph.get_state(config(run_id)).values)
        awaiting = bool(pending_interrupts(graph, config(run_id)))
        run_status = "awaiting_approval" if awaiting else str(values.get("status", "unknown"))
        return RunView(
            run_id=run_id,
            ticket_id=meta["ticket_id"],
            created_at=meta["created_at"],
            status=run_status,  # type: ignore[arg-type]
            intent=values.get("intent"),
            risk=values.get("risk"),
            draft=values.get("draft"),
            escalation_reason=values.get("escalation_reason"),
            steps=[StepView(**step) for step in values.get("history", [])],
            cost_eur=round(total_cost(values), 6),  # type: ignore[arg-type]
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/tickets", dependencies=auth, status_code=status.HTTP_201_CREATED)
    def submit_ticket(ticket: Ticket) -> RunView:
        run_id = str(uuid.uuid4())
        runs.add(run_id, ticket.id)
        with runs.lock_for(run_id):
            graph.invoke(initial_state(ticket, run_id), config(run_id))
        return view(run_id)

    @app.get("/runs/{run_id}", dependencies=auth)
    def get_run(run_id: str) -> RunView:
        return view(run_id)

    @app.get("/approvals", dependencies=auth)
    def pending_approvals() -> list[RunView]:
        return [
            run
            for run in (view(run_id) for run_id in runs.ids())
            if run.status == "awaiting_approval"
        ]

    def resume(run_id: str, decision: dict[str, str]) -> RunView:
        if runs.get(run_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
        with runs.lock_for(run_id):
            if not pending_interrupts(graph, config(run_id)):
                raise HTTPException(status.HTTP_409_CONFLICT, "Run is not waiting for approval")
            graph.invoke(Command(resume=decision), config(run_id))
        return view(run_id)

    @app.post("/runs/{run_id}/approve", dependencies=auth)
    def approve(run_id: str) -> RunView:
        return resume(run_id, {"decision": "approve", "comment": ""})

    @app.post("/runs/{run_id}/reject", dependencies=auth)
    def reject(run_id: str, body: RejectRequest) -> RunView:
        return resume(run_id, {"decision": "reject", "comment": body.comment})

    return app


def main() -> None:
    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()
    uvicorn.run(
        create_app(),
        host=os.getenv("SIA_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
    )
