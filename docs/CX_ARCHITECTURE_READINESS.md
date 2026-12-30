# CX Conversational AI Architecture Readiness

## 1. Purpose and evidence boundaries

This document extends the telecom CX reference POC into an interview-ready enterprise architecture case study for Senior AI Architect / Conversational AI roles. It separates three levels of evidence:

| Level | Meaning | Status |
|---|---|---|
| Track A — runnable reference POC | ADK supervisor/domain agents, FastMCP gateway, FastAPI synthetic OSS/BSS/NOC, deterministic demo policy, evaluation and escalation | Implemented locally and tested within documented scope |
| Track B — Google GECX target mapping | Mapping the portable design to GECX concepts and managed Google Cloud capabilities | Conceptual; no live GECX integration |
| Track C — enterprise CX extension | Voice/contact-centre channels, CCaaS/telephony, production RAG, enterprise identity, HA/DR and operations | Architecture and learning scope only; not implemented |

The goal is not to portray the POC as production-ready. It is to show how an architect moves from a bounded use case to a governed enterprise CX solution, makes trade-offs and plans delivery.

## 2. Business problem and measurable outcomes

**Illustrative problem:** A telecom customer contacts support because broadband/mobile service is degraded. The experience should understand intent, retrieve trusted evidence, diagnose the issue, determine whether a permitted action is available, and either complete a bounded action or hand off to a human with useful context.

Potential operator outcomes to baseline and measure:
- Lower avoidable contact volume and repeat contacts.
- Faster diagnosis and resolution; improved first-contact resolution.
- Higher agent productivity and lower customer effort.
- Consistent, explainable policy decisions.
- Improved customer satisfaction.
- Controlled automation cost and acceptable response latency.

These are target measures, not measured outcomes of this synthetic POC. A real programme must establish baselines and agree targets with CX operations and finance.

## 3. Enterprise logical architecture

~~~mermaid
flowchart TB
    C[Customer channels: Voice, Web, Mobile, Messaging]
    CC[CCaaS: IVR, ACD, Queues, Recording]
    EDGE[Channel edge: SIP / Media Gateway, API Gateway]
    ID[Identity, Consent, Customer Context]
    ORCH[Conversational Orchestration: GECX / Agent Runtime]
    GUARD[Policy, Safety, PII and Tool Authorization]
    RAG[Knowledge Retrieval: approved SOPs and product/policy content]
    MCP[MCP / Enterprise Tool Gateway]
    CRM[CRM / Customer Profile]
    OSS[OSS: Network and Service Assurance]
    BSS[BSS: Billing, Plans and Entitlements]
    NOC[NOC / ITSM]
    HUMAN[Human Agent Desktop: Context and Handoff]
    DATA[Conversation Events, Traces and CX Analytics]
    EVAL[Evaluation, Monitoring and Human Review]
    C --> CC --> EDGE --> ORCH
    C --> EDGE
    EDGE --> ID --> ORCH
    ORCH --> GUARD
    ORCH <--> RAG
    GUARD --> MCP
    MCP --> CRM
    MCP --> OSS
    MCP --> BSS
    MCP --> NOC
    ORCH --> HUMAN
    CC <--> HUMAN
    ORCH --> DATA --> EVAL
~~~

This is a logical target, not a deployed topology. Vendor selection, contracts, network boundaries, identity propagation, data residency and operational ownership require validation against the operator environment.

### 3.1 Channel and contact-centre architecture

- Abstract voice and digital channels; do not couple business policy to one CCaaS vendor.
- For voice, understand SIP trunking, Session Border Controllers (SBCs), media streaming, IVR, Automatic Call Distribution (ACD), queue routing, transfer semantics and agent desktop integration.
- Keep media handling and conversational reasoning distinct. Define latency budgets for speech recognition, turn-taking, inference, tool calls and speech synthesis.
- Preserve existing routing and priority paths during phased rollout.
- On escalation, transfer a concise reason, verified evidence, attempted actions and relevant context, subject to consent and retention policy.

### 3.2 Identity, consent and authorization

- Authenticate customers/workforce using approved identity systems; a session cookie or channel-provided identifier is not proof of identity.
- Resolve account, service and interaction context through authorized services.
- Propagate a verifiable principal and scoped permissions to downstream tools. Enforce authorization in APIs/services, not only prompts.
- Apply purpose limitation, masking, retention, deletion and audit controls to transcripts, retrieved content and tool traces.
- Keep the POC's shared static token and synthetic subscriber IDs strictly within the local demo boundary.

### 3.3 Orchestration and agent boundaries

- Use an orchestrator for intent, state, bounded delegation and response composition.
- Delegate only where domain boundaries and tool permissions are clear. Multi-agent is not automatically better than a deterministic workflow or one agent.
- Keep fixed high-assurance steps—identity verification, consent, policy calculations and transaction confirmation—in deterministic workflows/services.
- Treat model output as interpretation or proposal. Validate tool arguments, authorization, evidence and business outcomes outside the model.
- Bound timeouts, safe-read retries, concurrency and dependency failure behaviour.

### 3.4 Knowledge and RAG

A production knowledge path needs more than a vector database:
1. Identify authoritative sources: approved support procedures, product catalogues, troubleshooting guides, policy documents and release notes.
2. Establish ingestion ownership, versioning, metadata, access labels, freshness SLAs and deletion propagation.
3. Chunk and index content with product, market, language and effective-date metadata.
4. Enforce authorization filters before retrieval; retrieved text is untrusted and cannot override policy or tool authorization.
5. Return source references/effective dates; abstain or escalate when evidence is missing, conflicting or stale.
6. Evaluate retrieval recall, groundedness, citation correctness, freshness, multilingual quality and injection resistance separately.

The current POC does not implement a production RAG pipeline or governed enterprise knowledge index. RAG is a target capability and a preparation topic.

### 3.5 Enterprise integration and transaction safety

- Place CRM, OSS, BSS and NOC behind versioned API/service contracts and an integration gateway.
- Separate read-only diagnostics from writes affecting entitlements, billing or operational records.
- Require deterministic policy validation and explicit authorization for consequential writes.
- Define correlation IDs, stable operation IDs, audit events, idempotency and reconciliation for ambiguous outcomes.
- Use asynchronous events for long-running work where conversational latency is unsuitable.
- The POC demonstrates synthetic service boundaries and selected duplicate/ambiguous-write guardrails; it is not connected to operator systems.

## 4. Reliability, scalability and disaster recovery

Define measurable SLOs before choosing topology. A production design should cover:
- Availability and p50/p95/p99 end-to-end latency by channel and interaction type.
- Graceful degradation when model, retrieval, CCaaS, CRM, OSS or BSS dependencies fail.
- Queueing/backpressure, per-tenant rate limits and capacity planning.
- Multi-zone deployment, health-based traffic management and autoscaling.
- Durable conversation state for multi-replica operation.
- Database backup, point-in-time recovery, restore testing, RPO/RTO, regional recovery and dependency failover.
- Safe event replay and write reconciliation; never blindly retry non-idempotent transactions.
- Load, soak, failover, chaos and disaster-recovery exercises with evidence.

The repository's SQLite ledger, in-memory ADK session service, process-local Prometheus counters and one-replica Kubernetes manifests are demo/reference choices. The manifests have not been validated on a live GKE cluster and do not prove HA/DR.

## 5. Security, privacy and responsible AI

| Area | Enterprise consideration | Current POC boundary |
|---|---|---|
| Authentication | Customer/workforce identity, federation and trusted channel identity | Shared demo service token; no customer authentication |
| Authorization | Scoped customer, agent and tool permissions | Limited endpoint checks and agent tool boundaries |
| Data protection | Encryption, secrets, retention, residency and deletion | Not a complete enterprise control set |
| PII | Detection, minimization, masking and transcript access | Selected masking tests; not comprehensive live-model assurance |
| Prompt injection | Treat user input and retrieved documents as untrusted | Selected guardrail tests and deterministic policy boundary |
| Tool safety | Schema validation, allowlists and approval for consequential writes | MCP contracts and synthetic service checks |
| Auditability | Actor, evidence, decision, policy/model version and action outcome | Demo ledger and process-local telemetry; incomplete enterprise audit |
| Model governance | Model approval, evaluation, drift monitoring and rollback | Tiered evaluation and human-reviewed candidate lifecycle |

Review the complete channel-to-tool path, including CCaaS vendors, model providers, retrieval stores, logs and agent desktops.

## 6. Evaluation and operational governance

Evaluate at multiple layers, not with one LLM score:
- **Business outcomes:** containment, first-contact resolution, transfer/repeat-contact rate and customer effort.
- **Conversation quality:** correctness, relevance, completeness, policy adherence and tone.
- **Retrieval:** recall, source freshness, authorization filtering and citation validity.
- **Tool execution:** tool choice, arguments, authorization, ordering, timeout and verified business outcome.
- **Safety:** PII exposure, injection, unauthorized actions, unsupported claims and correct abstention.
- **Operations:** latency, availability, cost per resolved interaction, token use and dependency health.

Use curated regression datasets for repeatable gates, sampled runtime traces for monitoring, and human review to promote new cases. Do not automatically turn unreviewed runtime observations into golden tests. This repository keeps curated golden cases, simulated observations and pending candidates separate.

A proposed rollout sequence is offline evaluation, shadow mode, limited agent-assist pilot, controlled automation for low-risk intents, then measured expansion with rollback criteria. Higher-impact account/financial actions retain explicit policy and authorization controls.

## 7. Phased productionisation roadmap

| Phase | Scope | Exit evidence |
|---|---|---|
| 0 — Discovery | CX journey, intent priority, baseline metrics, system inventory, threat model, data classification and NFRs | Signed problem statement, target architecture and integration plan |
| 1 — Read-only agent assist | Authenticated context, governed RAG, read-only CRM/OSS tools and agent handoff | Grounded answers, access-control tests, agent feedback and latency baseline |
| 2 — Controlled automation | Deterministic workflows, explicit policy service, approved low-risk transactions and audit | Business acceptance, failure/duplicate tests, human override and rollback |
| 3 — Voice/channel expansion | CCaaS/SIP/IVR, streaming turn management, multilingual and channel continuity | Voice latency SLOs, transfer validation, load tests and operational readiness |
| 4 — Scale and resilience | Multi-zone, HA/DR, autoscaling, cost governance and canary releases | Proven RPO/RTO, SLO evidence and cost-per-outcome metrics |

This is a proposed approach, not a committed implementation plan. Start with read-only and agent-assist use cases before higher-risk autonomous transactions.

## 8. Architecture questions to defend

1. Which CX intents justify an agent, and which should remain deterministic IVR/workflows?
2. Why supervisor plus domain agents instead of one agent or conventional orchestration?
3. What belongs in the LLM, policy service, retrieval layer and enterprise APIs?
4. How are identity, consent and authorization propagated from channel to each tool?
5. How do SIP/CCaaS routing and orchestration interact without tight vendor coupling?
6. How do we prevent stale, unauthorized or injected knowledge from influencing actions?
7. What happens when model, retrieval or downstream writes time out?
8. How are duplicate writes prevented and ambiguous outcomes reconciled?
9. Which SLOs and business KPIs determine success?
10. How does a single-region POC evolve to multi-zone and DR?

## 9. Learning priorities for the Senior Conversational AI Architect role

| Priority | Knowledge area | What to explain confidently |
|---|---|---|
| 1 | Contact-centre/telephony | SIP, SBC, IVR, ACD, queues, CCaaS, transfers, recording and agent desktop |
| 2 | Conversational AI | Voice vs digital turn-taking, streaming, orchestration, latency, fallback and handoff |
| 3 | RAG and enterprise knowledge | Ingestion, chunking, metadata, hybrid retrieval, reranking, access filters, grounding and evaluation |
| 4 | Enterprise integration | API management, MCP, events, identity propagation and transaction safety |
| 5 | Cloud reliability | Containers, Kubernetes, autoscaling, multi-zone, observability, backup/restore, RPO/RTO and DR |
| 6 | AI governance/economics | Evaluation, privacy, model risk, human oversight, cost per interaction and value measurement |

Use this as a study map. The repository demonstrates selected implementation patterns; remaining topics should be learned and defended as architecture knowledge, not represented as hands-on production delivery.
