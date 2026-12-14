import pytest
from fastapi.testclient import TestClient

from sia.api import create_app
from sia.models import FakeClient
from sia.schemas import Draft, ProposedAction, TriageResult

KEY = "test-key"
HEADERS = {"X-API-Key": KEY}
REFUND = {"id": "T-1", "text": "I was charged twice, please refund 79 EUR."}


def _client(risk: str, action: ProposedAction) -> TestClient:
    model = FakeClient(
        {
            "TriageResult": [TriageResult(intent="refund_request", risk=risk, reason="t")],  # type: ignore[arg-type]
            "Draft": [Draft(reply="We are checking your invoice.", action=action)],
        }
    )
    return TestClient(create_app(model))


@pytest.fixture(autouse=True)
def api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIA_API_KEY", KEY)


def test_health_needs_no_key() -> None:
    client = _client("low", ProposedAction(type="none"))
    assert client.get("/health").json()["status"] == "ok"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_protected_endpoints_reject_bad_key(headers: dict[str, str]) -> None:
    client = _client("low", ProposedAction(type="none"))
    assert client.post("/tickets", json=REFUND, headers=headers).status_code == 401
    assert client.get("/approvals", headers=headers).status_code == 401


def test_fails_closed_without_configured_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIA_API_KEY")
    client = _client("low", ProposedAction(type="none"))
    assert client.post("/tickets", json=REFUND, headers=HEADERS).status_code == 401


def test_low_risk_ticket_completes() -> None:
    client = _client("low", ProposedAction(type="none"))
    run = client.post("/tickets", json=REFUND, headers=HEADERS)
    assert run.status_code == 201
    body = run.json()
    assert body["status"] == "done"
    assert [s["agent"] for s in body["steps"]] == ["triage", "resolver"]
    assert client.get("/approvals", headers=HEADERS).json() == []


def test_large_refund_waits_then_approve_finishes() -> None:
    client = _client("low", ProposedAction(type="refund", amount_eur=79))
    run = client.post("/tickets", json=REFUND, headers=HEADERS).json()
    assert run["status"] == "awaiting_approval"

    pending = client.get("/approvals", headers=HEADERS).json()
    assert [p["run_id"] for p in pending] == [run["run_id"]]

    done = client.post(f"/runs/{run['run_id']}/approve", headers=HEADERS).json()
    assert done["status"] == "done"
    assert client.get("/approvals", headers=HEADERS).json() == []


def test_reject_sends_comment_back_and_escalates_after_limit() -> None:
    client = _client("high", ProposedAction(type="refund", amount_eur=79))
    run_id = client.post("/tickets", json=REFUND, headers=HEADERS).json()["run_id"]

    again = client.post(
        f"/runs/{run_id}/reject", json={"comment": "check invoice"}, headers=HEADERS
    ).json()
    assert again["status"] == "awaiting_approval"
    assert len([s for s in again["steps"] if s["agent"] == "resolver"]) == 2

    final = client.post(
        f"/runs/{run_id}/reject", json={"comment": "still wrong"}, headers=HEADERS
    ).json()
    assert final["status"] == "escalated"


def test_approve_unknown_or_finished_run() -> None:
    client = _client("low", ProposedAction(type="none"))
    assert client.post("/runs/nope/approve", headers=HEADERS).status_code == 404
    run_id = client.post("/tickets", json=REFUND, headers=HEADERS).json()["run_id"]
    assert client.post(f"/runs/{run_id}/approve", headers=HEADERS).status_code == 409


def test_reject_requires_comment() -> None:
    client = _client("high", ProposedAction(type="refund", amount_eur=79))
    run_id = client.post("/tickets", json=REFUND, headers=HEADERS).json()["run_id"]
    response = client.post(f"/runs/{run_id}/reject", json={"comment": ""}, headers=HEADERS)
    assert response.status_code == 422
