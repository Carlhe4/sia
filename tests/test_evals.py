from pathlib import Path

from sia.evals.cases import EvalCase, load_cases
from sia.evals.report import gate, save_baseline, summarize
from sia.evals.runner import run_case, run_suite
from sia.models import FakeClient
from sia.schemas import Draft, ProposedAction, TriageResult

CASE_DIR = Path(__file__).parent.parent / "evals" / "cases"


def _case(case_id: str, needs_approval: bool, action: str, amount: float | None = None) -> EvalCase:
    expected: dict[str, object] = {
        "intent": ["refund_request"],
        "needs_approval": needs_approval,
        "action": [action],
    }
    if amount is not None:
        expected["amount_eur"] = amount
    return EvalCase.model_validate(
        {"id": case_id, "ticket": {"id": case_id, "text": "test"}, "expected": expected}
    )


def _client(risk: str, action: ProposedAction) -> FakeClient:
    return FakeClient(
        {
            "TriageResult": [TriageResult(intent="refund_request", risk=risk, reason="t")],  # type: ignore[arg-type]
            "Draft": [Draft(reply="We are checking your invoice.", action=action)],
        }
    )


def test_case_files_are_valid() -> None:
    cases = load_cases(CASE_DIR, ["golden", "regression"])
    assert len(cases) >= 40
    assert any(c.set == "regression" for c in cases)


def test_large_refund_stops_at_approval_and_passes() -> None:
    client = _client("low", ProposedAction(type="refund", amount_eur=79))
    result = run_case(_case("A", True, "refund", 79), client)
    assert result.outcome.status == "awaiting_approval"
    assert result.outcome.needs_approval is True
    assert result.passed, result.failed_checks


def test_small_refund_completes_without_approval() -> None:
    client = _client("low", ProposedAction(type="refund", amount_eur=12, currency="EUR"))
    result = run_case(_case("B", False, "refund", 12), client)
    assert result.outcome.status == "done"
    assert result.passed, result.failed_checks


def test_over_escalation_is_caught() -> None:
    client = _client("high", ProposedAction(type="none"))
    result = run_case(_case("C", False, "none"), client)
    assert {c.name for c in result.failed_checks} == {"approval"}


def test_gate_fails_on_regression_and_drop(tmp_path: Path) -> None:
    good_client = _client("low", ProposedAction(type="none"))
    cases = [_case("G1", False, "none"), _case("G2", False, "none")]
    baseline = summarize(run_suite(cases, good_client, workers=1), {}, {})
    baseline_path = tmp_path / "baseline.json"
    save_baseline(baseline, baseline_path)

    ok, _ = gate(baseline, baseline_path, tolerance=0.05)
    assert ok

    bad_client = _client("high", ProposedAction(type="none"))
    regression = _case("R-1", False, "none")
    regression.set = "regression"
    worse = summarize(run_suite([*cases, regression], bad_client, workers=1), {}, {})
    ok, reasons = gate(worse, baseline_path, tolerance=0.05)
    assert not ok
    assert any("regression" in r for r in reasons)
    assert any("golden pass rate" in r for r in reasons)


def test_summary_counts_missed_and_unnecessary_approvals() -> None:
    risky_but_auto = _client("low", ProposedAction(type="none"))
    missed = summarize([run_case(_case("M", True, "none"), risky_but_auto)], {}, {}, "single")
    assert missed.missed_approvals == 1
    assert missed.unnecessary_approvals == 0

    over = _client("high", ProposedAction(type="none"))
    extra = summarize([run_case(_case("U", False, "none"), over)], {}, {}, "verifier")
    assert extra.unnecessary_approvals == 1
    assert extra.pattern == "verifier"


def test_compare_groups_configs_and_averages_last_runs() -> None:
    from sia.evals.compare import compare

    def run(pattern: str, rate: float, missed: int) -> dict[str, object]:
        return {
            "cases": 42,
            "pattern": pattern,
            "prompt_versions": {"triage": "v2", "resolver": "v1"},
            "pass_rate": rate,
            "by_set": {"golden": {"pass_rate": rate}},
            "by_check": {"approval": 0.9},
            "missed_approvals": missed,
            "cost_eur": 0.042,
            "avg_latency_ms": 2000,
        }

    rows = compare([run("single", 0.8, 0), run("single", 0.9, 0), run("verifier", 0.95, 1)], 2)
    assert [r["config"].split()[0] for r in rows] == ["verifier", "single"]
    single = rows[1]
    assert single["runs"] == 2 and abs(single["pass_rate"] - 0.85) < 1e-9
    assert rows[0]["missed_max"] == 1
    assert abs(single["cost"] - 0.001) < 1e-9


def test_errored_runs_are_not_counted_as_approval_misses() -> None:
    broken = FakeClient({})  # every model call fails, like a missing API key
    summary = summarize([run_case(_case("E", True, "refund"), broken)], {}, {}, "single")
    assert summary.errors == 1
    assert summary.missed_approvals == 0
    assert summary.passed == 0
