import asyncio
from unittest.mock import Mock

import httpx
import pytest

import mcp_server


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.json_error = None

    def json(self):
        if self.json_error:
            raise self.json_error
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "http://backend/test")
            response = httpx.Response(self.status_code, request=request, text=self.text)
            raise httpx.HTTPStatusError("backend error", request=request, response=response)


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error

    async def get(self, *args, **kwargs):
        if self.error:
            raise self.error
        return self.response

    async def post(self, *args, **kwargs):
        if self.error:
            raise self.error
        return self.response


def run(coro):
    return asyncio.run(coro)


def test_oss_unavailable_is_not_a_successful_diagnosis(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(error=httpx.ConnectError("offline")))
    result = run(mcp_server.diagnose_tower_anomaly("BLR-SEC4"))
    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == "TELEMETRY_UNAVAILABLE"
    assert result["human_action_required"] is True


def test_oss_http_error_is_explicit(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(503, {"detail": "down"})))
    result = run(mcp_server.diagnose_tower_anomaly("BLR-SEC4"))
    assert result["tool_status"] == "ERROR"
    assert result["http_status"] == 503


def test_bss_unavailable_has_no_business_decision(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(error=httpx.ConnectError("offline")))
    result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))
    assert result["tool_status"] == "ERROR"
    assert result["business_decision_completed"] is False
    assert result["human_action_required"] is True


def test_bss_success_is_explicitly_marked(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(200, {"decision_status": "NO_REBATE", "plan_type": "POSTPAID_FIBER", "eligible_days": 0, "compensation_granted": "NONE", "escalation_required": False, "policy_reason": "No qualifying outage."})))
    result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))
    assert result["tool_status"] == "SUCCESS"
    assert result["business_decision_completed"] is True


def test_noc_unavailable_does_not_claim_ticket_created(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(error=httpx.ConnectError("offline")))
    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "ERROR"
    assert result["ticket_created"] is False
    assert result["ticket_outcome"] == "UNKNOWN"
    assert result["retryable"] is False
    assert result["human_action_required"] is True
    assert "may have been committed" in result["message"]


def test_noc_success_confirms_ticket_created(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(201, {"ticket_id": "NOC-123", "status": "OPEN", "assigned_queue": "NOC-P1"})))
    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "SUCCESS"
    assert result["ticket_created"] is True
    assert result["ticket_id"] == "NOC-123"
    assert result["status"] == "OPEN"
    assert result["tool_status"] == "SUCCESS"


@pytest.mark.parametrize("tool_name,expected_error", [
    ("diagnose_tower_anomaly", "OSS_INVALID_RESPONSE"),
    ("evaluate_sla_rebate", "BSS_INVALID_RESPONSE"),
    ("create_noc_escalation_ticket", "NOC_OUTCOME_UNKNOWN"),
])
def test_invalid_json_from_backend_fails_closed(monkeypatch, tool_name, expected_error):
    response = FakeResponse(200, {})
    response.json_error = ValueError("invalid json")
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=response))
    if tool_name == "diagnose_tower_anomaly":
        result = run(mcp_server.diagnose_tower_anomaly("BLR-SEC4"))
    elif tool_name == "evaluate_sla_rebate":
        result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))
    else:
        result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == expected_error
    if tool_name == "evaluate_sla_rebate":
        assert result["business_decision_completed"] is False
    if tool_name == "create_noc_escalation_ticket":
        assert result["ticket_created"] is False


def test_oss_missing_required_field_fails_closed(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(200, {"sector_id": "BLR-SEC4"})))
    result = run(mcp_server.diagnose_tower_anomaly("BLR-SEC4"))
    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == "OSS_INVALID_RESPONSE"


def test_bss_missing_decision_fields_fails_closed(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(200, {"decision_status": "NO_REBATE"})))
    result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))
    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == "BSS_INVALID_RESPONSE"
    assert result["business_decision_completed"] is False


def test_noc_missing_ticket_fields_fails_closed(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(201, {"ticket_id": "NOC-123", "status": "OPEN"})))
    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == "NOC_OUTCOME_UNKNOWN"
    assert result["ticket_created"] is False
    assert result["ticket_outcome"] == "UNKNOWN"
    assert result["human_action_required"] is True
    assert result["retryable"] is False


@pytest.mark.parametrize("status_code", [401, 403, 409, 503])
def test_bss_http_rejections_never_claim_a_business_decision(monkeypatch, status_code):
    response = FakeResponse(status_code, {"detail": "backend rejected request"}, "backend rejected request")
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=response))

    result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))

    assert result["tool_status"] == "ERROR"
    assert result["error_type"] == "BSS_BACKEND_REJECTED_REQUEST"
    assert result["http_status"] == status_code
    assert result["business_decision_completed"] is False
    assert result["retryable"] is (status_code >= 500)


@pytest.mark.parametrize("status_code", [400, 401, 403, 409, 503])
def test_noc_http_rejections_never_claim_a_ticket(monkeypatch, status_code):
    response = FakeResponse(status_code, {"detail": "backend rejected request"}, "backend rejected request")
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=response))

    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))

    assert result["tool_status"] == "ERROR"
    assert result["http_status"] == status_code
    assert result["ticket_created"] is False
    assert result["human_action_required"] is True
    assert result["retryable"] is False
    if status_code >= 500:
        assert result["ticket_outcome"] == "UNKNOWN"
        assert result["error_type"] == "NOC_BACKEND_OUTCOME_UNKNOWN"
    else:
        assert result["ticket_outcome"] == "REJECTED"
        assert result["error_type"] == "NOC_BACKEND_REJECTED_REQUEST"



def test_shared_http_client_has_bounded_timeouts_and_connection_limits(monkeypatch):
    monkeypatch.setattr(mcp_server, "_http_client", None)

    client = mcp_server._get_http_client()

    assert client.timeout.connect == 2.0
    assert client.timeout.read == 5.0
    assert client.timeout.write == 5.0
    assert client.timeout.pool == 2.0
    assert mcp_server.HTTP_MAX_CONNECTIONS == 50
    assert mcp_server.HTTP_MAX_KEEPALIVE_CONNECTIONS == 20

    run(mcp_server._close_http_client())


def test_gateway_shutdown_closes_shared_http_client(monkeypatch):
    class CloseTrackingClient:
        is_closed = False

        def __init__(self):
            self.close_calls = 0

        async def aclose(self):
            self.close_calls += 1
            self.is_closed = True

    client = CloseTrackingClient()
    monkeypatch.setattr(mcp_server, "_http_client", client)

    run(mcp_server._close_http_client())

    assert client.is_closed is True
    assert client.close_calls == 1
    assert mcp_server._http_client is None


def test_gateway_shutdown_is_safe_when_client_is_absent(monkeypatch):
    monkeypatch.setattr(mcp_server, "_http_client", None)

    run(mcp_server._close_http_client())

    assert mcp_server._http_client is None



def test_fastmcp_lifespan_closes_shared_client_on_shutdown(monkeypatch):
    class CloseTrackingClient:
        is_closed = False

        def __init__(self):
            self.close_calls = 0

        async def aclose(self):
            self.close_calls += 1
            self.is_closed = True

    client = CloseTrackingClient()
    monkeypatch.setattr(mcp_server, "_http_client", client)

    async def exercise_lifespan():
        async with mcp_server._gateway_lifespan(None) as state:
            assert state == {}
            assert mcp_server._http_client is client
        assert client.is_closed is True
        assert client.close_calls == 1
        assert mcp_server._http_client is None

    run(exercise_lifespan())


def test_mcp_schema_declares_distinct_success_and_error_variants():
    import json
    from pathlib import Path

    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "specs" / "mcp_tools.schema.json").read_text()
    )
    tools_by_name = {item["name"]: item for item in schema["tools"]}

    for tool_name in ("diagnose_tower_anomaly", "evaluate_sla_rebate", "create_noc_escalation_ticket"):
        variants = tools_by_name[tool_name]["outputSchema"]["oneOf"]
        assert len(variants) == 2
        assert variants[0]["properties"]["tool_status"]["const"] == "SUCCESS"
        assert variants[1]["properties"]["tool_status"]["const"] == "ERROR"
        assert "tool_status" in variants[0]["required"]
        assert "tool_status" in variants[1]["required"]

    noc_error = tools_by_name["create_noc_escalation_ticket"]["outputSchema"]["oneOf"][1]
    assert {"ticket_outcome", "ticket_created", "human_action_required"}.issubset(
        noc_error["required"]
    )


def test_openapi_documents_backend_health_and_uncertain_noc_outcome():
    from pathlib import Path

    spec = (Path(__file__).resolve().parents[1] / "specs" / "openapi.yaml").read_text()

    assert "/healthz:" in spec
    assert '"503":' in spec
    assert "ticket creation outcome may be unknown" in spec
    assert "Tower does not belong to the supplied sector" in spec


def test_published_openapi_response_schemas_match_fastapi_models():
    import yaml
    from pathlib import Path
    from backend import app

    published = yaml.safe_load(
        (Path(__file__).resolve().parents[1] / "specs" / "openapi.yaml").read_text()
    )
    generated = app.openapi()
    published_schemas = published["components"]["schemas"]
    generated_schemas = generated["components"]["schemas"]

    for schema_name in (
        "TowerTelemetryResponse",
        "SlaRebateRequest",
        "SlaRebateResponse",
        "NocTicketRequest",
        "NocTicketResponse",
    ):
        assert published_schemas[schema_name]["required"] == generated_schemas[schema_name]["required"]
        assert set(published_schemas[schema_name]["properties"]) == set(
            generated_schemas[schema_name]["properties"]
        )

    assert published["paths"]["/healthz"]["get"]["operationId"] == "getBackendHealth"
