# Low-Level Design (LLD): Runtime Flow, Simulated Policy, Observability & Evaluation

## 1. End-to-End Runtime & Closed-Loop Sequence Diagram

```text
Subscriber / UI      Supervisor Agent       OSS Telemetry Agent      BSS SLA Agent          Escalation / Insights & Eval

      |                     |                        |                     |                              |
      |--(1) "5G down 28h   |                        |                     |                              |
      |  BLR-SEC4+rebate"-->|                        |                     |                              |
      |                     |--(2) Mask PII &        |                     |                              |
      |                     |  route OSS check------>|                     |                              |
      |                     |                        |--(3) MCP: diagnose_ |                              |
      |                     |                        |  tower_anomaly()    |                              |
      |                     |<-(4) OUTAGE: 28.0h     |                     |                              |
      |                     |  (demo outage thresholds)------|                     |                              |
      |                     |                        |                     |                              |
      |                     |--(5) Route BSS SLA     |                     |                              |
      |                     |  evaluation----------->|-------------------->|                              |
      |                     |                        |                     |--(6) MCP: evaluate_          |
      |                     |                        |                     |  sla_rebate() [SQLite]       |
      |                     |<-(7) Demo decision      |                     |                              |
      |                     |  Policy result only----|---------------------|                              |
      |                     |                        |                     |                              |
      |                     |--(8) If Escalated: NOC |                     |                              |
      |                     |  Ticket + Agent Assist |                     |                              |
      |                     |  & Emit /metrics------>|-------------------->|----------------------------->|
      |                     |                        |                     |  • /metrics & /insights UI   |
      |                     |                        |                     |  • Runtime observation / candidate harvest  |
      |<-(9) Root Cause + --|                        |                     |                              |
      |  Rebate / Handoff   |                        |                     |                              |
```

## 2. Simulated Policy Profile (Not a TRAI Compliance Matrix)

The pure deterministic policy engine in `policy_engine.py` illustrates separation of model reasoning from business decisions. Inputs are plan type, monthly rental, a seeded sector-level outage duration/status, and a disputed amount. Outputs include decision status, demo eligible-day count, compensation description, escalation flag, and policy reason.

| Scenario | Demo behaviour |
|---|---|
| Outage at or below 4 hours | Returns `REJECTED_BELOW_SNO_THRESHOLD` |
| Retail outage above 4 and up to 24 hours | Records a simulated boundary outcome without retail compensation |
| Retail outage above 24 hours | Uses a simplified duration formula for postpaid rebate or prepaid validity extension |
| Enterprise or critical hardware fault | Flags provisional MSA handling and P1 human escalation |
| Requested amount above INR 500 | Blocks the simulated request and requires human review |
| Calculated rebate above INR 500 | Blocks the simulated rebate and requires human review |

**Known limitations:** the current model does not ingest outage start/end timestamps, split outage duration by calendar day, aggregate cells in a district or LSA, determine affected subscriber populations, evaluate force-majeure exclusions, or implement regulatory reporting. A single sector-level fixture cannot establish a statutory SNO. Do not use it to calculate real customer compensation. See [Regulatory Scope](REGULATORY_SCOPE.md).

## 3. Persistence, Duplicate Claims & NOC Write Outcomes

- **BSS duplicate-claim guardrail:** SQLite enforces `UNIQUE(subscriber_id, sector_id, claim_date)` for approved claims. A second matching claim returns HTTP `409`; it does not replay the original response. This prevents a second ledger insertion but is not an idempotency-key implementation.
- **NOC ticket persistence:** successful tickets are stored in SQLite and can be retrieved from the local ticket ledger. The create endpoint currently has no caller-supplied idempotency key. Repeating a request can create another ticket.
- **Ambiguous NOC write:** if the MCP gateway loses the response or receives an ambiguous server response, it returns `ticket_outcome: UNKNOWN`, disables automatic retry, and requires a human to reconcile the NOC ledger. It must not claim the ticket definitely was or was not created.
- **Why no payload-hash key:** identical ticket payloads can represent separate real incidents. A payload hash alone would incorrectly collapse legitimate requests. A future idempotency design needs a stable incident/operation ID supplied by the orchestrator, persisted with a canonical payload hash and original response, plus explicit conflict behaviour if the same key is reused with a different payload.

The current SQLite persistence and in-memory ADK sessions are single-node reference choices, not a distributed transaction or production-grade exactly-once guarantee.

## 4. Process-Local Telemetry (`Prometheus /metrics` & `/insights`)

- `telecom_oss_queries_total` -> Tracks OSS cell-tower anomaly diagnostic volume
- `telecom_bss_evaluations_total` & `telecom_noc_tickets_total` -> Inputs to a demo containment indicator; because counters are process-local and reset on restart, this is not a durable operational KPI.
- `telecom_sla_rebates_inr_total` -> Tracks the amount represented by approved synthetic demo decisions; it does not measure real financial leakage or post actual billing credits.
- `telecom_guardrail_blocks_total` -> Counts selected simulated approval-cap blocks; it is not a comprehensive prompt-injection detection metric.

## 5. MCP Gateway HTTP Client Lifecycle

The FastMCP gateway owns one shared `httpx.AsyncClient` for backend connection pooling. The client uses bounded connect (2s), read (5s), write (5s), and pool-acquisition (2s) timeouts, with a maximum of 50 connections and 20 keep-alive connections. A FastMCP lifespan hook closes the client during graceful server shutdown and clears the module reference.

These settings bound ordinary backend calls; they do not guarantee recovery from process termination, network partitions, or ambiguous write outcomes. In particular, a NOC write with a lost response remains `UNKNOWN` and must be reconciled against the ticket ledger before retry. The lifecycle tests exercise client configuration and cleanup, not a full deployed MCP transport shutdown.
