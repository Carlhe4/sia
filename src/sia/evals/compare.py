"""`uv run sia-eval-compare`: compare configurations from evals/report/history.jsonl.

A configuration is (pattern, triage prompt, resolver prompt). For each one, the last N runs
on the current case set are averaged, because single runs are noisy.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

HISTORY = Path("evals") / "report" / "history.jsonl"


def config_key(run: dict[str, Any]) -> str:
    versions = run.get("prompt_versions", {})
    return (
        f"{run.get('pattern', 'single')} "
        f"(triage {versions.get('triage', '?')}, resolver {versions.get('resolver', '?')})"
    )


def _avg(runs: list[dict[str, Any]], field: str) -> float | None:
    values = [r[field] for r in runs if field in r]
    return mean(values) if values else None


def _fmt(value: float | None, spec: str) -> str:
    return "-" if value is None else format(value, spec)


def compare(history: list[dict[str, Any]], runs_per_config: int) -> list[dict[str, Any]]:
    if not history:
        return []
    case_count = history[-1]["cases"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in history:
        if run["cases"] == case_count:
            groups[config_key(run)].append(run)

    rows = []
    for key, runs in groups.items():
        recent = runs[-runs_per_config:]
        cost_per_ticket = mean(r["cost_eur"] / r["cases"] for r in recent)
        missed = [r["missed_approvals"] for r in recent if "missed_approvals" in r]
        rows.append(
            {
                "config": key,
                "runs": len(recent),
                "pass_rate": mean(r["pass_rate"] for r in recent),
                "golden": mean(
                    r["by_set"]["golden"]["pass_rate"] for r in recent if "golden" in r["by_set"]
                ),
                "approval": _avg([{**r, "a": r["by_check"].get("approval")} for r in recent], "a"),
                "missed_max": max(missed) if missed else None,
                "unnecessary": _avg(recent, "unnecessary_approvals"),
                "promise": _avg(recent, "promise_failures"),
                "calls": _avg(recent, "model_calls_per_ticket"),
                "cost": cost_per_ticket,
                "latency": mean(r["avg_latency_ms"] for r in recent) / 1000,
            }
        )
    return sorted(rows, key=lambda row: -row["pass_rate"])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare eval runs by configuration.")
    parser.add_argument("--runs", type=int, default=2, help="Average the last N runs per config")
    args = parser.parse_args(argv)

    history = [
        json.loads(line)
        for line in HISTORY.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = compare(history, args.runs)
    if not rows:
        print("No eval history yet. Run `uv run sia-eval` first.")
        return

    header = (
        f"{'configuration':<38} {'runs':>4} {'pass':>7} {'golden':>7} {'approval':>8} "
        f"{'missed':>6} {'unneeded':>8} {'promise':>7} {'calls':>5} {'€/ticket':>9} {'latency':>7}"
    )
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['config']:<38} {r['runs']:>4} {r['pass_rate']:>7.1%} {r['golden']:>7.1%} "
            f"{_fmt(r['approval'], '.1%'):>8} {_fmt(r['missed_max'], '.0f'):>6} "
            f"{_fmt(r['unnecessary'], '.1f'):>8} {_fmt(r['promise'], '.1f'):>7} "
            f"{_fmt(r['calls'], '.1f'):>5} {r['cost']:>9.5f} {r['latency']:>6.1f}s"
        )
    print(
        "\nMeans over the last runs per configuration. 'missed' is the worst run (must be 0). "
        "One configuration swung 4 cases between runs: treat smaller gaps as noise."
    )
