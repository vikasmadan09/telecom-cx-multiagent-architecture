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
