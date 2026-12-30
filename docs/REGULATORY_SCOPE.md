# Regulatory Scope and Demo Policy Boundary

## Purpose

This repository demonstrates architecture and engineering patterns using synthetic telecom scenarios. Its policy engine is a deterministic simulated demo policy, not a legal rules engine, operator billing implementation, or TRAI compliance certification.

## Official reference

TRAI published the Standards of Quality of Service of Access (Wireline and Wireless) and Broadband (Wireline and Wireless) Service (Amendment) Regulations, 2026 in the Gazette of India on 1 December 2026. The notification states that most provisions commence on 1 January 2027, with specified provisions commencing on 1 April 2027.

Official Gazette PDF: https://www.trai.gov.in/sites/default/files/2026-12/Regulation_01122026.pdf

Relevant provisions include district/LSA-level outage definitions and, for an SNO continuing beyond 24 hours, proportional postpaid rent rebate and prepaid validity extension for affected/registered subscribers, as applicable. The regulation's affected-day calculation uses outage duration exceeding 12 hours in a calendar day; force-majeure incidences recorded and reported as prescribed may be excluded.

Consult the Gazette text and applicable principal regulations for exact scope, commencement dates, definitions, measurement methods and exclusions. This repository does not reproduce or implement the full regulatory framework.

## What the current POC does not implement

The current policy engine consumes seeded plan type, monthly rental, a single sector-level outage-hours value and a tower status. It does not model:

- Administrative district boundaries or LSA cell aggregation.
- Applicable subscriber denominators or affected-subscriber cohorts.
- Calendar-day outage start/end segmentation.
- Force-majeure evidence and exclusions.
- Regulatory reporting deadlines, audit evidence or operator compliance reports.
- Actual billing/validity crediting systems or customer account entitlements.

The demo's 4-hour and 24-hour boundaries are illustrative. The INR 500 ceiling is a local human-review guardrail, not a TRAI threshold. The 10-hour NOC target is a demo value, not a universal statutory MTTR requirement.

## Safe portfolio wording

Use: "Implemented a deterministic simulated telecom policy engine with explicit guardrails and human escalation, informed by a review of TRAI's QoS amendment."

Do not use: "TRAI-compliant", "statutory rebate engine", "automatically applies mandated compensation", or "production billing integration".