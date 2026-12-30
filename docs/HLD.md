# High-Level Design (HLD): Telecom 5G Anomaly & Customer Experience Agent

## 1. Executive Summary

A portfolio reference architecture demonstrating an Agentic AI layer around synthetic telecom **Operations Support Systems (OSS)** and **Business Support Systems (BSS)**. Track A implements an ADK supervisor with three domain agents, FastMCP tools, FastAPI APIs, a deterministic simulated policy engine, SQLite demo ledger, human escalation, and evaluation controls. It is not connected to operator systems and does not determine statutory subscriber entitlements.

---

## 2. Architecture Scope: Implemented ADK POC (Track A) vs. Conceptual GECX Target (Track B)

This repository separates the **implemented local reference POC (`Track A`)** from a **conceptual Enterprise GECX target (`Track B`)**. The target is an architecture mapping exercise, not a claim of feature parity or a deployed GECX integration:

```text
====================================================================================================
TRACK A: IMPLEMENTED LOCAL POC                     | TRACK B: CONCEPTUAL ENTERPRISE GECX TARGET
(Local reference POC; synthetic data)| (How a Telco Maps Track A onto Google GECX)
====================================================================================================
                                                  |
[1. CHANNEL & CONVERSATIONAL AGENT]               | [1. TELEPHONY & CX AGENT STUDIO]
• ADK Web Chat UI + Built-in Demo Guide (:7860)   | • Genesys Cloud / Avaya SBC (SIP Trunk)
• Supervisor Router Agent (Intent + PII Masking)  | • CX Agent Studio (Generative Playbooks +
• 3 Least-Privilege Sub-Agents (OSS, BSS, NOC)    |   Deterministic Flows for OTP & SLA Math)
• Session State: ADK In-Memory Session Store      | • Cloud DLP (PII Scrubbing) & Model Armor
                                                  | • Memorystore Redis (Multi-Pod Session State)
                                                  |
[2. TOOL & LEGACY INTEGRATION GATEWAY]            | [2. SHARED MCP & ENTERPRISE API LAYER]
• Streamable HTTP FastMCP Server (:8001)          | • Enterprise API / MCP contracts to be designed
• Strips verbose gNodeB RF logs (~45% token save) | • GKE / Cloud Run Pods (Zero-Trust K8s
• Shared local-demo service token & PII masking    |   NetworkPolicy: Default-Deny Egress)
• FastAPI OSS/BSS/NOC + SQLite Ledger (:8000)     | • Cloud SQL PostgreSQL (ACID Billing Ledger)
                                                  |
[3. AGENT ASSIST & HUMAN ESCALATION]              | [3. GECX AGENT ASSIST DESKTOP OVERLAY]
• Escalation Sub-Agent creates SQLite P1/P2 NOC   | • Warm SIP Transfer + UUI Context Headers
  Ticket (10h demo MTTR target) & outputs clean   | • Embedded <agent-assist-ui-modules> in
  Markdown Warm-Handoff Card (PII masked)         |   Genesys/Salesforce + Cloud Run UI Connector
                                                  |
[4. INSIGHTS, OBSERVABILITY & CLOSED-LOOP EVAL]   | [4. CX INSIGHTS & CONTINUOUS LEARNING]
• Prometheus /metrics + Built-in /insights UI +   | • GECX Conversational Insights + BigQuery
  exportable Grafana JSON dashboard               | • 5% Baseline + 100% Exception Log Sampler
• Tier-1 deterministic policy baseline + Tier-2 Gemini judge (when credentials are configured) | • Weekly CX Ops Human SME Review Queue
• Live exception hook auto-harvests PII-scrubbed  | • CI/CD Eval Gate & 10% Canary Rollout
  edge cases into evals/golden_dataset.json       |
====================================================================================================
```

---

## 3. Closed-Loop Evaluation & Continuous Learning Pipeline

1. **Evidence Harvesting (Implemented in `backend.py` & `closed_loop_eval.py`):**
   - Runtime observations are written to `runtime_observations.jsonl`; deterministic evaluation findings are written to `harvested_candidates.jsonl`. Neither file changes the curated golden baseline. Candidate promotion requires an explicitly approved, separately authored schema-v2 test case.
   - *Enterprise GECX Extension (Track B):* Adds a **5% random sampler** across healthy voice/chat calls in BigQuery and captures explicit customer thumbs-down signals from the channel UI.
2. **Tiered Cost-Optimized Evaluation (Implemented in `evals/closed_loop_eval.py`):**
   - **Tier 1 (Deterministic Policy Baseline):** Compares the pure `policy_engine.py` decision output against each curated golden case. HTTP integration, idempotency, and agent orchestration are separate test concerns; they must not be inferred from this unit-level tier.
   - **Tier 2 (Sampled / Anomalous Traces — Low Cost):** Lightweight **Gemini LLM-as-a-Judge** scoring evidence groundedness against the supplied simulated-policy trace (`1–5` rubric). It is not a legal or regulatory auditor.
   - **Tier 3 (Human-in-the-Loop — Enterprise GECX Blueprint):** Weekly CX Operations review of flagged edge cases before promoting new regression scenarios to CI/CD.

---

## 4. Non-Functional Requirements and Scope Boundaries

### Simulated policy and security boundaries (Track A)
- The local policy profile uses synthetic thresholds and a fixed set of sector/subscriber fixtures. It is not a legal rules engine and does not implement district/LSA aggregation, affected-subscriber determination, calendar-day outage segmentation, force-majeure exclusions, or statutory reporting.
- The `INR 500` ceiling is a demo control, not a TRAI-mandated threshold.
- Telemetry KPI values are seeded examples; they are not live measurements or a complete QoS compliance calculation.
- See [Regulatory Scope](REGULATORY_SCOPE.md) before interpreting the scenarios.
- **Demo security boundary:** A shared static local-demo Bearer token is checked on BSS/NOC write endpoints using constant-time comparison. It is not JWT validation, subscriber identity propagation, per-user authorization, or a production zero-trust implementation. OSS reads, metrics and the insights page are not authenticated in this local POC. Subscriber identifiers are masked in selected logs and dashboard output; this is not a complete PII governance control. The demo policy has an INR 500 human-review ceiling and a SQLite uniqueness constraint for one claim per subscriber/sector/date.

### Enterprise Telephony & Multi-Pod Benchmarks (Track B Blueprint)
- **Voice Streaming Latency:** `< 800 ms` p95 target when integrated with Genesys/Avaya SIP trunks (Track A operates over asynchronous text chat).
- **Multi-Pod Availability:** `99.9%` SLA when scaled across stateless GKE replicas backed by Cloud SQL PostgreSQL and Memorystore Redis.

---

## 5. Deployment Topology: Local POC vs. Reference Kubernetes Manifests

- **Single-Container Runtime (`Dockerfile` + `start.sh`):** Packages the backend (`:8000`), MCP gateway (`:8001`) and ADK UI (`:7860`) into one container for local/demo execution. Startup waits for backend database readiness and MCP TCP readiness; the shell supervisor stops the container if any required process exits. Docker health reports backend readiness only. Browser session IDs use 128 bits of randomness; set `COOKIE_SECURE=true` when the UI is served over HTTPS. No cloud deployment or cost guarantee is implied.
- **Multi-Pod Kubernetes Reference (`deploy/k8s/deployments.yaml` & `network-policy.yaml`):** Shows the three processes as separate reference Deployments with one replica each (`oss-bss-backend`, `fastmcp-gateway`, `adk-orchestrator`) wired via `TELECOM_BACKEND_URL` and `TELECOM_MCP_URL`, segmented by ingress `NetworkPolicy` rules. The policies are not a complete zero-trust posture: egress is unrestricted, and ADK is permitted to reach the backend for the `/insights` proxy. Backend readiness checks SQLite; MCP and ADK use TCP socket probes. These manifests remain reference-only and have not been validated against a live GKE cluster.
