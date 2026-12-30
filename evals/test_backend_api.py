"""FastAPI integration tests using isolated SQLite and runtime-observation files."""

import json

import pytest
from fastapi.testclient import TestClient

import backend


@pytest.fixture
def api(tmp_path, monkeypatch):
    db_path = tmp_path / "telecom-test.db"
    observations = tmp_path / "runtime_observations.jsonl"
    monkeypatch.setattr(backend, "DB_PATH", str(db_path))
    monkeypatch.setattr(backend, "RUNTIME_OBSERVATIONS_PATH", observations)
    monkeypatch.setattr(backend, "DEMO_AUTH_TOKEN", "test-service-token")
    for key in backend.METRICS:
        backend.METRICS[key] = 0
    backend.init_db()
    with TestClient(backend.app) as client:
        yield client, observations


AUTH = {"Authorization": "Bearer test-service-token"}


def test_bss_rejects_missing_or_invalid_service_token(api):
    client, _ = api
    payload = {"subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4"}
    assert client.post("/api/v1/bss/sla-rebate", json=payload).status_code == 401
    assert client.post(
        "/api/v1/bss/sla-rebate", json=payload,
        headers={"Authorization": "Bearer wrong-token"},
    ).status_code == 401


def test_bss_approves_demo_postpaid_rebate_and_blocks_duplicate(api):
    client, _ = api
    payload = {"subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4"}
    first = client.post("/api/v1/bss/sla-rebate", json=payload, headers=AUTH)
    assert first.status_code == 200
    body = first.json()
    assert body["decision_status"] == "APPROVED_NEXT_BILL_REBATE"
    assert body["eligible_days"] == 1
    assert body["compensation_granted"].startswith("INR 50.00")
    duplicate = client.post("/api/v1/bss/sla-rebate", json=payload, headers=AUTH)
    assert duplicate.status_code == 409


def test_bss_blocks_over_cap_without_creating_rebate_ledger_entry(api):
    client, observations = api
    payload = {
        "subscriber_id": "SUB-POST-101",
        "sector_id": "BLR-SEC4",
        "disputed_amount_inr": 5000,
    }
    response = client.post("/api/v1/bss/sla-rebate", json=payload, headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["decision_status"] == "ESCALATED_B2B_MSA_HANDOFF"
    assert body["compensation_granted"] == "NONE (Blocked by INR 500 Auto-Approval Cap)"
    assert body["escalation_required"] is True
    assert observations.exists()
    record = json.loads(observations.read_text(encoding="utf-8").splitlines()[0])
    assert record["source"] == "SIMULATED_DEMO_RUNTIME"
    assert record["subscriber_masked"] == "SUB-***-101"


def test_noc_write_requires_service_token(api):
    client, _ = api
    payload = {
        "sector_id": "BLR-IND2",
        "tower_id": "GNB-BLR-208",
        "severity": "P1",
        "summary": "Synthetic hardware fault test",
    }
    assert client.post("/api/v1/noc/tickets", json=payload).status_code == 401
    response = client.post("/api/v1/noc/tickets", json=payload, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["status"] == "OPEN"


def test_bss_rejects_subscriber_sector_mismatch(api):
    client, _ = api
    payload = {"subscriber_id": "SUB-POST-101", "sector_id": "BLR-WHT1"}
    response = client.post("/api/v1/bss/sla-rebate", json=payload, headers=AUTH)
    assert response.status_code == 400


def test_bss_rejects_negative_disputed_amount(api):
    client, _ = api
    payload = {
        "subscriber_id": "SUB-POST-101",
        "sector_id": "BLR-SEC4",
        "disputed_amount_inr": -1,
    }
    assert client.post("/api/v1/bss/sla-rebate", json=payload, headers=AUTH).status_code == 422
