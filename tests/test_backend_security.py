import pytest
from fastapi.testclient import TestClient

import backend


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "DB_PATH", str(tmp_path / "telecom-test.db"))
    monkeypatch.setattr(backend, "RUNTIME_OBSERVATIONS_PATH", tmp_path / "observations.jsonl")
    backend.init_db()
    return TestClient(backend.app)


def test_bss_write_rejects_missing_authorization(client):
    response = client.post(
        "/api/v1/bss/sla-rebate",
        json={"subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize("authorization", ["Basic local-demo-token", "Bearer wrong-token", "Bearer "])
def test_bss_write_rejects_invalid_authorization(client, authorization):
    response = client.post(
        "/api/v1/bss/sla-rebate",
        json={"subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4"},
        headers={"Authorization": authorization},
    )
    assert response.status_code == 401


def test_bss_write_accepts_configured_demo_service_token(client):
    response = client.post(
        "/api/v1/bss/sla-rebate",
        json={"subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4"},
        headers={"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"},
    )
    assert response.status_code == 200


def test_bss_write_rejects_subscriber_sector_mismatch(client):
    response = client.post(
        "/api/v1/bss/sla-rebate",
        json={"subscriber_id": "SUB-POST-101", "sector_id": "BLR-WHT1"},
        headers={"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"},
    )
    assert response.status_code == 400


def test_noc_write_rejects_missing_authorization(client):
    response = client.post(
        "/api/v1/noc/tickets",
        json={"sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041", "severity": "P1", "summary": "Test"},
    )
    assert response.status_code == 401


def test_noc_write_rejects_tower_not_owned_by_sector(client):
    response = client.post(
        "/api/v1/noc/tickets",
        json={"sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-112", "severity": "P1", "summary": "Test"},
        headers={"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"},
    )
    assert response.status_code == 400


def test_noc_write_accepts_valid_authorized_association(client):
    response = client.post(
        "/api/v1/noc/tickets",
        json={"sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041", "severity": "P1", "summary": "Test"},
        headers={"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"},
    )
    assert response.status_code == 201


def test_bss_duplicate_claim_is_rejected_and_ledger_remains_single_entry(client):
    headers = {"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"}
    payload = {
        "subscriber_id": "SUB-POST-101",
        "sector_id": "BLR-SEC4",
        "disputed_amount_inr": 100.0,
    }

    first = client.post("/api/v1/bss/sla-rebate", json=payload, headers=headers)
    second = client.post("/api/v1/bss/sla-rebate", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 409
    with backend.get_db() as conn:
        rows = conn.execute(
            "SELECT subscriber_id, sector_id FROM sla_ledger "
            "WHERE subscriber_id = ? AND sector_id = ?",
            ("SUB-POST-101", "BLR-SEC4"),
        ).fetchall()
    assert len(rows) == 1


def test_noc_ticket_creation_is_persisted_once_per_request(client):
    headers = {"Authorization": f"Bearer {backend.DEMO_AUTH_TOKEN}"}
    payload = {
        "sector_id": "BLR-SEC4",
        "tower_id": "GNB-BLR-041",
        "severity": "P1",
        "summary": "Synthetic backhaul outage requires NOC investigation.",
    }

    response = client.post("/api/v1/noc/tickets", json=payload, headers=headers)

    assert response.status_code == 201
    ticket = response.json()
    assert ticket["ticket_id"]
    assert ticket["status"] == "OPEN"
    with backend.get_db() as conn:
        row = conn.execute(
            "SELECT ticket_id, status FROM noc_tickets WHERE ticket_id = ?",
            (ticket["ticket_id"],),
        ).fetchone()
    assert row is not None
    assert row["status"] == "OPEN"


def test_backend_health_check_confirms_database_readiness(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "reachable"}


def test_backend_health_check_fails_when_database_is_unavailable(client, monkeypatch):
    def unavailable():
        raise backend.sqlite3.OperationalError("database unavailable")

    monkeypatch.setattr(backend, "get_db", unavailable)
    response = client.get("/healthz")

    assert response.status_code == 503
