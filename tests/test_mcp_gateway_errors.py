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

    def json(self):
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
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(200, {"decision_status": "NO_REBATE"})))
    result = run(mcp_server.evaluate_sla_rebate("SUB-POST-101", "BLR-SEC4"))
    assert result["tool_status"] == "SUCCESS"
    assert result["business_decision_completed"] is True


def test_noc_unavailable_does_not_claim_ticket_created(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(error=httpx.ConnectError("offline")))
    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "ERROR"
    assert result["ticket_created"] is False
    assert result["human_action_required"] is True


def test_noc_success_confirms_ticket_created(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_http_client", lambda: FakeClient(response=FakeResponse(201, {"ticket_id": "NOC-123", "status": "OPEN"})))
    result = run(mcp_server.create_noc_escalation_ticket("BLR-SEC4", "GNB-BLR-041", "P1", "test"))
    assert result["tool_status"] == "SUCCESS"
    assert result["ticket_created"] is True
    assert result["ticket_id"] == "NOC-123"
    assert result["status"] == "OPEN"
    assert result["tool_status"] == "SUCCESS"
