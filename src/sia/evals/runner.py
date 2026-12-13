"""Run eval cases through the real graph and collect outcomes.

Runs stop at the human-approval interrupt: for scoring we only need to know whether
approval was requested and what the draft was. Nothing is ever auto-approved.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from sia.config import DEFAULT_SETTINGS, Settings
from sia.evals.cases import EvalCase
from sia.evals.checks import CheckResult, Outcome, run_checks
from sia.graph import build_graph, initial_state, pending_interrupts
from sia.models import ModelClient


@dataclass
class CaseResult:
    case_id: str
    set: str
    tags: list[str]
    outcome: Outcome
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_checks(self) -> list[CheckResult]:
        return [check for check in self.checks if not check.passed]


def _outcome_from_state(
    state: dict[str, Any], awaiting: bool, error: str | None, latency_ms: int
) -> Outcome:
    history = state.get("history", [])
    status = "awaiting_approval" if awaiting else str(state.get("status", "unknown"))
    return Outcome(
        status="error" if error else status,
        needs_approval=awaiting,
        intent=state.get("intent"),
        risk=state.get("risk"),
        draft=state.get("draft"),
        escalation_reason=str(state.get("escalation_reason", "")),
        error=error,
        cost_eur=sum(step["cost_eur"] for step in history),
        input_tokens=sum(step["input_tokens"] for step in history),
        output_tokens=sum(step["output_tokens"] for step in history),
        latency_ms=latency_ms,
        steps=[step["agent"] for step in history],
    )


def run_case(
    case: EvalCase, model: ModelClient, settings: Settings = DEFAULT_SETTINGS
) -> CaseResult:
    graph = build_graph(model, settings, checkpointer=InMemorySaver())
    config: dict[str, Any] = {"configurable": {"thread_id": case.id}}
    start = time.perf_counter()
    error: str | None = None
    state: dict[str, Any] = {}
    awaiting = False
    try:
        graph.invoke(initial_state(case.ticket, case.id), config)
        state = dict(graph.get_state(config).values)
        awaiting = bool(pending_interrupts(graph, config))
    except Exception as exc:  # a failed case must not stop the suite
        error = f"{type(exc).__name__}: {exc}"
        try:
            state = dict(graph.get_state(config).values)
        except Exception:
            state = {}
    latency_ms = int((time.perf_counter() - start) * 1000)
    outcome = _outcome_from_state(state, awaiting, error, latency_ms)
    return CaseResult(case.id, case.set, case.tags, outcome, run_checks(case, outcome))


def run_suite(
    cases: list[EvalCase],
    model: ModelClient,
    settings: Settings = DEFAULT_SETTINGS,
    workers: int = 4,
    on_result: Callable[[CaseResult], None] | None = None,
) -> list[CaseResult]:
    results: list[CaseResult] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for result in pool.map(lambda c: run_case(c, model, settings), cases):
            results.append(result)
            if on_result:
                on_result(result)
    return results
