"""Scoring, history, baseline and the CI gate."""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sia.evals.runner import CaseResult


@dataclass
class Summary:
    timestamp: str
    commit: str
    prompt_versions: dict[str, str]
    models: dict[str, str]
    cases: int
    passed: int
    pass_rate: float
    by_set: dict[str, dict[str, float]]
    by_check: dict[str, float]
    failed_cases: list[str]
    cost_eur: float
    input_tokens: int
    output_tokens: int
    avg_latency_ms: int
    pattern: str = "single"
    missed_approvals: int = 0  # risky tickets that skipped a human: must stay 0
    unnecessary_approvals: int = 0
    promise_failures: int = 0
    escalations: int = 0
    errors: int = 0
    model_calls_per_ticket: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


def git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
        dirty = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True)
        return out.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _failed(result: CaseResult, check: str) -> bool:
    return any(c.name == check and not c.passed for c in result.checks)


def summarize(
    results: list[CaseResult],
    prompt_versions: dict[str, str],
    models: dict[str, str],
    pattern: str = "single",
) -> Summary:
    total = len(results)
    passed = sum(r.passed for r in results)

    by_set: dict[str, dict[str, float]] = {}
    for name in sorted({r.set for r in results}):
        subset = [r for r in results if r.set == name]
        ok = sum(r.passed for r in subset)
        by_set[name] = {"cases": len(subset), "passed": ok, "pass_rate": ok / len(subset)}

    check_names: list[str] = []
    for r in results:
        for c in r.checks:
            if c.name not in check_names:
                check_names.append(c.name)
    by_check: dict[str, float] = {}
    for name in check_names:
        relevant = [c for r in results for c in r.checks if c.name == name]
        by_check[name] = sum(c.passed for c in relevant) / len(relevant)

    return Summary(
        timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
        commit=git_commit(),
        prompt_versions=prompt_versions,
        models=models,
        cases=total,
        passed=passed,
        pass_rate=passed / total if total else 0.0,
        by_set=by_set,
        by_check=by_check,
        failed_cases=[r.case_id for r in results if not r.passed],
        cost_eur=round(sum(r.outcome.cost_eur for r in results), 6),
        input_tokens=sum(r.outcome.input_tokens for r in results),
        output_tokens=sum(r.outcome.output_tokens for r in results),
        avg_latency_ms=int(sum(r.outcome.latency_ms for r in results) / total) if total else 0,
        pattern=pattern,
        # Errored runs never reached a decision, so they are failures, not approval misses.
        missed_approvals=sum(
            _failed(r, "approval") and not r.outcome.needs_approval and r.outcome.error is None
            for r in results
        ),
        unnecessary_approvals=sum(
            _failed(r, "approval") and r.outcome.needs_approval and r.outcome.error is None
            for r in results
        ),
        errors=sum(r.outcome.error is not None for r in results),
        promise_failures=sum(_failed(r, "no_unapproved_promise") for r in results),
        escalations=sum(r.outcome.status == "escalated" for r in results),
        model_calls_per_ticket=round(sum(len(r.outcome.steps) for r in results) / total, 2)
        if total
        else 0.0,
    )


def print_report(results: list[CaseResult], summary: Summary) -> None:
    failures = [r for r in results if not r.passed]
    if failures:
        print("\nFailed cases")
        for r in sorted(failures, key=lambda x: x.case_id):
            for c in r.failed_checks:
                print(f"  ✗ {r.case_id:<6} {c.name:<22} {c.detail}")

    print("\nChecks")
    for name, rate in summary.by_check.items():
        print(f"  {name:<22} {rate:6.1%}")

    print("\nSets")
    for name, stats in summary.by_set.items():
        print(
            f"  {name:<12} {int(stats['passed']):>3}/{int(stats['cases']):<3} "
            f"{stats['pass_rate']:6.1%}"
        )

    print(
        f"\nScore: {summary.passed}/{summary.cases} cases passed ({summary.pass_rate:.1%})"
        f"   pattern {summary.pattern}   prompts triage={summary.prompt_versions.get('triage')}"
        f" resolver={summary.prompt_versions.get('resolver')}"
    )
    print(
        f"Approvals: missed {summary.missed_approvals} (must be 0), "
        f"unnecessary {summary.unnecessary_approvals}   promise failures "
        f"{summary.promise_failures}   escalations {summary.escalations}   "
        f"errors {summary.errors}   "
        f"model calls/ticket {summary.model_calls_per_ticket}"
    )
    print(
        f"Cost: €{summary.cost_eur:.4f}   tokens {summary.input_tokens} in / "
        f"{summary.output_tokens} out   avg latency {summary.avg_latency_ms} ms"
        f"   commit {summary.commit}"
    )


def save_results(results: list[CaseResult], summary: Summary, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = summary.timestamp.replace(":", "").replace("-", "")
    path = out_dir / f"{stamp}.json"
    payload = {
        "summary": asdict(summary),
        "cases": [
            {
                "id": r.case_id,
                "set": r.set,
                "tags": r.tags,
                "passed": r.passed,
                "outcome": asdict(r.outcome),
                "checks": [asdict(c) for c in r.checks],
            }
            for r in results
        ],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def append_history(summary: Summary, history_path: Path) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(summary), ensure_ascii=False) + "\n")


def save_baseline(summary: Summary, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(summary), indent=2, ensure_ascii=False), encoding="utf-8")


def gate(summary: Summary, baseline_path: Path, tolerance: float) -> tuple[bool, list[str]]:
    """Pass only if every regression case passes and golden didn't drop beyond tolerance."""
    reasons: list[str] = []
    regression = summary.by_set.get("regression")
    if regression and regression["passed"] < regression["cases"]:
        failed = [c for c in summary.failed_cases if c.startswith("R-")]
        reasons.append(f"regression cases failing: {failed}")

    if baseline_path.exists():
        base = json.loads(baseline_path.read_text(encoding="utf-8"))
        base_golden = base.get("by_set", {}).get("golden", {}).get("pass_rate")
        golden = summary.by_set.get("golden", {}).get("pass_rate")
        if base_golden is not None and golden is not None and golden < base_golden - tolerance:
            reasons.append(
                f"golden pass rate {golden:.1%} < baseline {base_golden:.1%} - {tolerance:.0%}"
            )
    else:
        reasons.append(f"no baseline at {baseline_path} (run with --save-baseline first)")
    return (not reasons, reasons)
