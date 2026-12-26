# Low-Level Design (LLD): Sequence Flow, TRAI Matrix, Observability & Evals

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
      |                     |  (SNO >4h & >24h)------|                     |                              |
      |                     |                        |                     |                              |
      |                     |--(5) Route BSS SLA     |                     |                              |
      |                     |  evaluation----------->|-------------------->|                              |
      |                     |                        |                     |--(6) MCP: evaluate_          |
      |                     |                        |                     |  sla_rebate() [SQLite]       |
      |                     |<-(7) Approved: 1d      |                     |                              |
      |                     |  Bill Rebate INR 50----|---------------------|                              |
      |                     |                        |                     |                              |
      |                     |--(8) If Escalated: NOC |                     |                              |
      |                     |  Ticket + Agent Assist |                     |                              |
      |                     |  & Emit /metrics------>|-------------------->|----------------------------->|
      |                     |                        |                     |  • /metrics & /insights UI   |
      |                     |                        |                     |  • Live Golden Dataset Hook  |
      |<-(9) Root Cause + --|                        |                     |                              |
      |  Rebate / Handoff   |                        |                     |                              |
```

## 2. Deterministic TRAI QoS 2024/2026 Compensation Matrix (BSS Engine)

*Formula (`backend.py`):*
- `outage_hours <= 4.0` → Not an SNO.
- `4.0 < outage_hours <= 24.0` → SNO logged for 10-hr MTTR tracking; zero retail rebate due.
- `outage_hours > 24.0` → Mandatory rebate where `billable_days = int(outage_hours // 24) + (1 if (outage_hours % 24) > 12.0 else 0)` (e.g., `28.0h` = `1 full day` + `4h remainder` = `1 billable day`; `38.0h` = `2 billable days`), credited within 7 days.

| Plan Type (`plan_type`) | Verified Outage | Fault Severity | Engine Status | Deterministic Compensation | Escalation / NOC? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Any (`PREPAID` / `POSTPAID_FIBER`) | `<= 4.0 hrs` | `HEALTHY` / `DEGRADED` | `REJECTED_BELOW_SNO_THRESHOLD` | None (Shares live 5G latency/PRB KPIs) | **No** |
| Retail (`PREPAID` / `POSTPAID_FIBER`) | `4.1 to 24.0 hrs` | `SIGNIFICANT_OUTAGE` | `SNO_LOGGED_NO_REBATE_DUE` | None under TRAI 24-hr rule; logs 10-hr MTTR tracking | **No** (Optional NOC) |
| `PREPAID` | `> 24.0 hrs` (e.g., `28h` = 1d) | `SIGNIFICANT_OUTAGE` | `APPROVED_PREPAID_VALIDITY_EXT` | **+N Days Plan Validity Extension** (within 7 days) | **No** |
| `POSTPAID_FIBER` | `> 24.0 hrs` (e.g., `28h` = 1d) | `SIGNIFICANT_OUTAGE` | `APPROVED_NEXT_BILL_REBATE` | **Proportional Rent Rebate** (`(rent/30)*N`, e.g., `INR 50.00`, cap `INR 500`) | **No** (`>INR 500` escalates) |
| `ENTERPRISE_B2B` or Hardware Fault | `> 4.0 hrs` (MSA SLA) | `CRITICAL_HARDWARE_FAULT` | `ESCALATED_B2B_MSA_HANDOFF` | Provisional 5% B2B MSA credit + **P1 NOC Ticket** | **Yes** (Agent Assist Card) |

## 3. Live Telemetry (`Prometheus /metrics` & `/insights` -> `CX Insights` Mapping)

- `telecom_oss_queries_total` -> Tracks OSS cell-tower anomaly diagnostic volume
- `telecom_bss_evaluations_total` & `telecom_noc_tickets_total` -> Computes **CX Insights Containment Rate** (`(evaluations - escalations) / evaluations`)
- `telecom_sla_rebates_inr_total` -> Tracks **Financial Leakage / Next-Bill Rebate Governance**
- `telecom_guardrail_blocks_total` -> Tracks **Security & Prompt-Injection Cap Blocks (`> INR 500`)**
