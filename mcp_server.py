import logging
from contextlib import asynccontextmanager
import os
import re
from typing import Literal, Optional

import httpx
from fastmcp import FastMCP

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("telecom-fastmcp")

BACKEND_URL = os.getenv("TELECOM_BACKEND_URL", "http://localhost:8000").rstrip("/")
HTTP_CONNECT_TIMEOUT_SECONDS = 2.0
HTTP_READ_TIMEOUT_SECONDS = 5.0
HTTP_WRITE_TIMEOUT_SECONDS = 5.0
HTTP_POOL_TIMEOUT_SECONDS = 2.0
HTTP_MAX_CONNECTIONS = 50
HTTP_MAX_KEEPALIVE_CONNECTIONS = 20
# Shared local-demo service token; this is not JWT validation or end-user identity propagation.
DEMO_USER_JWT = f"Bearer {os.getenv('TELECOM_DEMO_BEARER_TOKEN', 'local-demo-token')}"

_http_client: Optional[httpx.AsyncClient] = None


@asynccontextmanager
async def _gateway_lifespan(server):
    """Close the shared backend HTTP client when the MCP server shuts down."""
    try:
        yield {}
    finally:
        await _close_http_client()


mcp = FastMCP(name="Telecom-OSS-BSS-MCP-Gateway", lifespan=_gateway_lifespan)


def _get_http_client() -> httpx.AsyncClient:
    """Return a shared async HTTP client with bounded connection and request timeouts."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        timeout = httpx.Timeout(connect=HTTP_CONNECT_TIMEOUT_SECONDS, read=HTTP_READ_TIMEOUT_SECONDS, write=HTTP_WRITE_TIMEOUT_SECONDS, pool=HTTP_POOL_TIMEOUT_SECONDS)
        limits = httpx.Limits(max_connections=HTTP_MAX_CONNECTIONS, max_keepalive_connections=HTTP_MAX_KEEPALIVE_CONNECTIONS)
        _http_client = httpx.AsyncClient(timeout=timeout, limits=limits)
    return _http_client


async def _close_http_client() -> None:
    """Close and clear the shared client; safe to call more than once."""
    global _http_client
    client, _http_client = _http_client, None
    if client is not None and not client.is_closed:
        await client.aclose()


def _extract_error_detail(resp: httpx.Response) -> str:
    """Safely extract FastAPI 'detail' message from an error response."""
    try:
        return str(resp.json().get("detail", resp.text))
    except ValueError:
        return resp.text or f"HTTP {resp.status_code}"


def _decode_json_object(resp: httpx.Response) -> dict:
    """Decode a backend JSON object; reject malformed or non-object payloads."""
    try:
        payload = resp.json()
    except ValueError as exc:
        raise ValueError("Backend returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Backend response must be a JSON object.")
    return payload


def mask_pii(identifier: str) -> str:
    """Mask subscriber IDs and 10-digit MSISDNs in telemetry logs."""
    masked = re.sub(r"\b(SUB-[A-Z]+-)(\d+)\b", r"SUB-***-\2", identifier)
    if masked != identifier:
        return masked
    if re.fullmatch(r"\d{10}", identifier):
        return f"XXXXXX{identifier[-4:]}"
    if len(identifier) <= 4:
        return "****"
    return f"{identifier[:4]}***{identifier[-3:]}"


@mcp.tool()
async def diagnose_tower_anomaly(sector_id: str) -> dict:
    """Queries synthetic OSS telemetry, trims verbose RF diagnostics, and reports illustrative KPI thresholds and the demo outage indicator. These are not regulatory determinations."""
    clean_sector = sector_id.strip().upper()
    logger.info("OSS Tool Invoked: diagnose_tower_anomaly(sector_id=%s)", clean_sector)

    client = _get_http_client()
    try:
        resp = await client.get(f"{BACKEND_URL}/api/v1/oss/towers/{clean_sector}")
        if resp.status_code >= 400:
            return {"tool_status": "ERROR", "error_type": "OSS_BACKEND_REJECTED_REQUEST", "http_status": resp.status_code, "retryable": resp.status_code >= 500, "message": _extract_error_detail(resp)}
        raw_data = _decode_json_object(resp)
        required_fields = {"sector_id", "tower_id", "status", "latency_ms", "uplink_packet_drop_pct", "prb_utilization_pct", "outage_hours", "is_trai_sno", "root_cause"}
        missing_fields = required_fields.difference(raw_data)
        if missing_fields:
            raise ValueError("OSS response missing required fields: " + ", ".join(sorted(missing_fields)))
    except httpx.HTTPStatusError as exc:
        logger.error("OSS Backend HTTP error (%s): %s", exc.response.status_code, _extract_error_detail(exc.response))
        return {"tool_status": "ERROR", "error_type": "OSS_BACKEND_HTTP_ERROR", "http_status": exc.response.status_code, "retryable": exc.response.status_code >= 500, "message": _extract_error_detail(exc.response)}
    except httpx.RequestError as exc:
        logger.error("OSS Backend unreachable: %s", exc)
        return {"tool_status": "ERROR", "error_type": "TELEMETRY_UNAVAILABLE", "retryable": True, "human_action_required": True, "message": "OSS telemetry unavailable; no diagnosis completed. Human NOC triage is required."}
    except ValueError as exc:
        logger.error("OSS Backend returned an invalid payload: %s", exc)
        return {"tool_status": "ERROR", "error_type": "OSS_INVALID_RESPONSE", "retryable": False, "human_action_required": True, "message": str(exc)}

    # Payload Trimming (ADR-002): Strip raw_rf_diagnostics to save LLM context tokens
    return {
        "tool_status": "SUCCESS",
        "sector_id": raw_data["sector_id"],
        "tower_id": raw_data["tower_id"],
        "business_status": raw_data["status"],
        "latency_ms": raw_data["latency_ms"],
        "uplink_packet_drop_pct": raw_data["uplink_packet_drop_pct"],
        "prb_utilization_pct": raw_data["prb_utilization_pct"],
        "outage_hours": raw_data["outage_hours"],
        "is_trai_sno": raw_data["is_trai_sno"],
        "root_cause": raw_data["root_cause"],
        "trai_benchmarks_breached": {
            "latency_over_50ms": raw_data["latency_ms"] > 50.0,
            "uplink_drop_over_2pct": raw_data["uplink_packet_drop_pct"] > 2.0,
            "prb_load_over_90pct": raw_data["prb_utilization_pct"] > 90.0,
        },
    }


@mcp.tool()
async def evaluate_sla_rebate(
    subscriber_id: str,
    sector_id: str,
    disputed_amount_inr: float = 0.0,
) -> dict:
    """Executes the local deterministic simulated policy for prepaid validity-extension or postpaid next-bill rebate scenarios. It does not determine statutory eligibility or connect to billing systems."""
    clean_sub = subscriber_id.strip().upper()
    clean_sector = sector_id.strip().upper()
    logger.info("BSS Tool Invoked: evaluate_sla_rebate(subscriber=%s, sector=%s)", mask_pii(clean_sub), clean_sector)

    payload = {
        "subscriber_id": clean_sub,
        "sector_id": clean_sector,
        "disputed_amount_inr": disputed_amount_inr,
    }
    headers = {"Authorization": DEMO_USER_JWT}

    client = _get_http_client()
    try:
        resp = await client.post(f"{BACKEND_URL}/api/v1/bss/sla-rebate", json=payload, headers=headers)
        if resp.status_code >= 400:
            return {"tool_status": "ERROR", "error_type": "BSS_BACKEND_REJECTED_REQUEST", "http_status": resp.status_code, "retryable": resp.status_code >= 500, "human_action_required": resp.status_code in (401, 403, 409) or resp.status_code >= 500, "business_decision_completed": False, "message": _extract_error_detail(resp)}
        result = _decode_json_object(resp)
        required_fields = {"decision_status", "plan_type", "eligible_days", "compensation_granted", "escalation_required", "policy_reason"}
        missing_fields = required_fields.difference(result)
        if missing_fields:
            raise ValueError("BSS response missing required fields: " + ", ".join(sorted(missing_fields)))
        result["tool_status"] = "SUCCESS"
        result["business_decision_completed"] = True
        return result
    except httpx.RequestError as exc:
        logger.error("BSS Backend unreachable: %s", exc)
        return {"tool_status": "ERROR", "error_type": "BSS_BACKEND_UNAVAILABLE", "retryable": True, "human_action_required": True, "business_decision_completed": False, "message": "BSS service unavailable; no SLA decision was completed."}
    except ValueError as exc:
        logger.error("BSS Backend returned an invalid payload: %s", exc)
        return {"tool_status": "ERROR", "error_type": "BSS_INVALID_RESPONSE", "retryable": False, "human_action_required": True, "business_decision_completed": False, "message": str(exc)}


@mcp.tool()
async def create_noc_escalation_ticket(
    sector_id: str,
    tower_id: str,
    severity: Literal["P1", "P2", "P3"],
    summary: str,
) -> dict:
    """Creates a simulated Tier-2 NOC ticket using the demo severity and routing rules; the 10-hour target is illustrative, not a statutory service-level commitment."""
    payload = {
        "sector_id": sector_id.strip().upper(),
        "tower_id": tower_id.strip().upper(),
        "severity": severity.strip().upper(),
        "summary": summary.strip(),
    }
    logger.info("NOC Tool Invoked: create_noc_escalation_ticket(sector=%s, severity=%s)", payload["sector_id"], payload["severity"])

    client = _get_http_client()
    try:
        resp = await client.post(f"{BACKEND_URL}/api/v1/noc/tickets", json=payload, headers={"Authorization": DEMO_USER_JWT})
        if resp.status_code >= 400:
            outcome_unknown = resp.status_code >= 500
            return {
                "tool_status": "ERROR",
                "error_type": "NOC_BACKEND_OUTCOME_UNKNOWN" if outcome_unknown else "NOC_BACKEND_REJECTED_REQUEST",
                "http_status": resp.status_code,
                "ticket_outcome": "UNKNOWN" if outcome_unknown else "REJECTED",
                "retryable": False,
                "ticket_created": False,
                "human_action_required": True,
                "message": (
                    "Backend returned a server error; ticket creation may have committed. "
                    "Reconcile against the NOC ticket ledger before any retry."
                    if outcome_unknown else _extract_error_detail(resp)
                ),
            }
        result = _decode_json_object(resp)
        required_fields = {"ticket_id", "status", "assigned_queue"}
        missing_fields = required_fields.difference(result)
        if missing_fields:
            raise ValueError("NOC response missing required fields: " + ", ".join(sorted(missing_fields)))
        result["tool_status"] = "SUCCESS"
        result["ticket_created"] = True
        return result
    except httpx.RequestError as exc:
        logger.error("NOC Backend unreachable: %s", exc)
        return {
            "tool_status": "ERROR",
            "error_type": "NOC_BACKEND_OUTCOME_UNKNOWN",
            "ticket_outcome": "UNKNOWN",
            "retryable": False,
            "ticket_created": False,
            "human_action_required": True,
            "message": (
                "NOC request outcome is unknown because the backend connection failed; "
                "a ticket may have been committed. Reconcile against the NOC ticket ledger "
                "before any retry or manual duplicate creation."
            ),
        }
    except ValueError as exc:
        logger.error("NOC Backend returned an invalid payload: %s", exc)
        return {
            "tool_status": "ERROR",
            "error_type": "NOC_OUTCOME_UNKNOWN",
            "ticket_outcome": "UNKNOWN",
            "retryable": False,
            "ticket_created": False,
            "human_action_required": True,
            "message": (
                "NOC backend returned an invalid success response; ticket creation may have "
                "committed. Reconcile against the NOC ticket ledger before any retry. "
                f"Details: {exc}"
            ),
        }


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8001)
