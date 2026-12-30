# High-Level Design (HLD): Telecom 5G Anomaly & Customer Experience Agent

## 1. Executive Summary

A portfolio reference architecture demonstrating an Agentic AI layer around synthetic telecom **Operations Support Systems (OSS)** and **Business Support Systems (BSS)**. Track A implements an ADK supervisor with three domain agents, FastMCP tools, FastAPI APIs, a deterministic simulated policy engine, SQLite demo ledger, human escalation, and evaluation controls. It is not connected to operator systems and does not determine statutory subscriber entitlements.

---

## 2. Architecture Scope: Deployed Application (Track A) vs. Enterprise GECX Blueprint (Track B)

To provide a live, interactive application without incurring per-session Google Cloud GECX or Genesys/Avaya telephony licensing costs, this repository separates **what is built and running live (`Track A`)** from the **Enterprise GECX Adoption Blueprint (`Track B`)** showing how a telecom operator maps this exact core onto Google Cloud's managed CX stack:

```text
====================================================================================================
TRACK A: DEPLOYED APPLICATION (LIVE IN THIS REPO) | TRACK B: ENTERPRISE GECX ADOPTION BLUEPRINT
(Built & Running Live via ADK + FastMCP + FastAPI)| (How a Telco Maps Track A onto Google GECX)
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
• Streamable HTTP FastMCP Server (:8001)          | • Identical FastMCP Server & OpenAPI Specs
• Strips verbose gNodeB RF logs (~45% token save) | • GKE / Cloud Run Pods (Zero-Trust K8s
• Shared local-demo service token & PII masking    |   NetworkPolicy: Default-Deny Egress)
• FastAPI OSS/BSS/NOC + SQLite Ledger (:8000)     | • Cloud SQL PostgreSQL (ACID Billing Ledger)
                                                  |
[3. AGENT ASSIST & HUMAN ESCALATION]              | [3. GECX AGENT ASSIST DESKTOP OVERLAY]
• Escalation Sub-Agent creates SQLite P1/P2 NOC   | • Warm SIP Transfer + UUI Context Headers
  Ticket (10h TRAI MTTR target) & outputs clean   | • Embedded <agent-assist-ui-modules> in
  Markdown Warm-Handoff Card (PII masked)         |   Genesys/Salesforce + Cloud Run UI Connector
                                                  |
[4. INSIGHTS, OBSERVABILITY & CLOSED-LOOP EVAL]   | [4. CX INSIGHTS & CONTINUOUS LEARNING]
• Prometheus /metrics + Built-in /insights UI +   | • GECX Conversational Insights + BigQuery
  exportable Grafana JSON dashboard               | • 5% Baseline + 100% Exception Log Sampler
• Tier-1 Code Evals + Tier-2 Flash-Lite LLM Judge | • Weekly CX Ops Human SME Review Queue
• Live exception hook auto-harvests PII-scrubbed  | • CI/CD Eval Gate & 10% Canary Rollout
  edge cases into evals/golden_dataset.json       |
====================================================================================================
```

---

## 3. Closed-Loop Evaluation & Continuous Learning Pipeline

1. **Exception-Based Log Harvesting (Implemented Live in `backend.py` & `closed_loop_eval.py`):**
   - Runtime observations are written to `runtime_observations.jsonl`; deterministic evaluation findings are written to `harvested_candidates.jsonl`. Neither file changes the curated golden baseline. Candidate promotion requires an explicitly approved, separately authored schema-v2 test case.
   - *Enterprise GECX Extension (Track B):* Adds a **5% random sampler** across healthy voice/chat calls in BigQuery and captures explicit customer thumbs-down signals from the channel UI.
2. **Tiered Cost-Optimized Evaluation (Implemented in `evals/closed_loop_eval.py`):**
   - **Tier 1 (100% Automated Runs — Zero LLM Cost):** Deterministic Python/JSON assertions verifying SDD acceptance specs (`SPEC-01` through `SPEC-05`), HTTP `409` idempotency, and `INR 500` financial caps.
   - **Tier 2 (Sampled / Anomalous Traces — Low Cost):** Lightweight **Gemini LLM-as-a-Judge** scoring evidence groundedness against the supplied simulated-policy trace (`1–5` rubric). It is not a legal or regulatory auditor.
   - **Tier 3 (Human-in-the-Loop — Enterprise GECX Blueprint):** Weekly CX Operations review of flagged edge cases before promoting new regression scenarios to CI/CD.

---

## 4. Non-Functional Requirements (NFRs) & TRAI QoS Governance

### Simulated policy and security boundaries (Track A)
- The local policy profile uses synthetic thresholds and a fixed set of sector/subscriber fixtures. It is not a legal rules engine and does not implement district/LSA aggregation, affected-subscriber determination, calendar-day outage segmentation, force-majeure exclusions, or statutory reporting.
- The `INR 500` ceiling is a demo control, not a TRAI-mandated threshold.
- Telemetry KPI values are seeded examples; they are not live measurements or a complete QoS compliance calculation.
- See [Regulatory Scope](REGULATORY_SCOPE.md) before interpreting the scenarios.
- **Zero-Trust Security & Financial Guardrails:** A shared static local-demo Bearer token is checked on BSS/NOC writes; it is not JWT validation or end-user authentication; MSISDNs/subscriber IDs masked in logs and `/insights`; deterministic `INR 500` auto-approval ceiling; SQLite `UNIQUE(subscriber_id, sector_id, claim_date)` idempotency lock (`HTTP 409`).

### Enterprise Telephony & Multi-Pod Benchmarks (Track B Blueprint)
- **Voice Streaming Latency:** `< 800 ms` p95 target when integrated with Genesys/Avaya SIP trunks (Track A operates over asynchronous text chat).
- **Multi-Pod Availability:** `99.9%` SLA when scaled across stateless GKE replicas backed by Cloud SQL PostgreSQL and Memorystore Redis.

---

## 5. Deployment Topology: Single-Container Live App vs. Multi-Pod Kubernetes

- **Single-Container Runtime (`Dockerfile` + `start.sh`):** Packages `backend.py` (`:8000`), `mcp_server.py` (`:8001`), and `adk web` (`:7860`) into a single container for zero-cost hosting on Hugging Face Spaces / Cloud Run.
- **Multi-Pod Kubernetes Reference (`deploy/k8s/deployments.yaml` & `network-policy.yaml`):** Splits the three processes into independently scalable Deployments (`oss-bss-backend`, `fastmcp-gateway`, `adk-orchestrator`) wired via `TELECOM_BACKEND_URL` and `TELECOM_MCP_URL`, enforced by zero-trust Ingress `NetworkPolicy` isolation (blocking `adk-orchestrator` from reaching `oss-bss-backend` directly).
