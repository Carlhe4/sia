"""`uv run sia-eval`: score the agents on the labelled cases."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from sia.config import DEFAULT_SETTINGS, default_models
from sia.evals.cases import load_cases
from sia.evals.report import (
    append_history,
    gate,
    print_report,
    save_baseline,
    save_results,
    summarize,
)
from sia.evals.runner import CaseResult, run_suite
from sia.models import AnthropicClient, ModelClient
from sia.prompts import active_versions

EVAL_DIR = Path("evals")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run the eval suite.")
    parser.add_argument(
        "--set",
        choices=["golden", "regression", "all", "hard_dev", "hard_holdout"],
        default="all",
        help="all = golden + regression (the gated sets). Hard sets run only when named.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Only run the first N cases")
    parser.add_argument("--only", nargs="*", default=[], help="Only run these case ids")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--save-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true", help="Exit 1 if worse than baseline")
    parser.add_argument("--tolerance", type=float, default=0.05)
    parser.add_argument("--no-history", action="store_true", help="Don't append to history")
    args = parser.parse_args(argv)

    sets = ["golden", "regression"] if args.set == "all" else [args.set]
    cases = load_cases(EVAL_DIR / "cases", sets)
    if args.only:
        cases = [c for c in cases if c.id in set(args.only)]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("No cases selected.")
        return 1

    versions = active_versions()
    models = {agent: alias for agent, alias in DEFAULT_SETTINGS.agent_models.items()}
    specs = default_models()
    model_ids = {agent: specs[alias].model_id for agent, alias in models.items()}
    pattern = DEFAULT_SETTINGS.pattern
    print(
        f"Running {len(cases)} cases   pattern {pattern}   triage={versions['triage']} "
        f"resolver={versions['resolver']}   models {sorted(set(model_ids.values()))}"
    )

    def progress(result: CaseResult) -> None:
        mark = "✓" if result.passed else "✗"
        print(mark, end="", flush=True)

    model: ModelClient = AnthropicClient()
    results = run_suite(cases, model, workers=args.workers, on_result=progress)
    print()

    summary = summarize(results, versions, model_ids, pattern)
    print_report(results, summary)
    path = save_results(results, summary, EVAL_DIR / "results")
    print(f"Details: {path}")

    if not args.no_history:
        append_history(summary, EVAL_DIR / "report" / "history.jsonl")
    if args.save_baseline:
        save_baseline(summary, EVAL_DIR / "baseline.json")
        print(f"Saved baseline: {summary.passed}/{summary.cases} ({summary.pass_rate:.1%})")
    if args.gate:
        ok, reasons = gate(summary, EVAL_DIR / "baseline.json", args.tolerance)
        if not ok:
            print("\nGATE FAILED")
            for reason in reasons:
                print(f"  - {reason}")
            return 1
        print("\nGATE PASSED")
    return 0


def entrypoint() -> None:
    sys.exit(main())
