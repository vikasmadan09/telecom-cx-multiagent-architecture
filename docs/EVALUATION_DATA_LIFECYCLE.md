# Evaluation Data Lifecycle and Candidate Promotion

## Data stores

| Store | Purpose | Write authority |
|---|---|---|
| `golden_dataset.json` | Curated regression cases used as the trusted evaluation baseline | Human-reviewed promotion only |
| `runtime_observations.jsonl` | Scrubbed observations emitted by the simulated demo runtime | Runtime observation harvester |
| `harvested_candidates.jsonl` | Deterministic evaluation findings and non-passing judge outcomes awaiting review | Evaluation harvester |

Runtime observations and harvested candidates are not production telemetry and are not trusted baseline cases. This repository uses simulated OSS/BSS data; it is not connected to live subscriber or billing systems.

## Candidate lifecycle

```text
Simulated runtime / deterministic evaluation
                 |
                 v
       Runtime observations / candidates
                 |
                 v
          Human review
           /       \
       Reject     Approve
                    |
                    v
       Golden regression dataset
```

The LLM judge cannot promote or modify baseline records. A candidate is only eligible for promotion when it is pending review and contains a non-empty scrubbed payload. Judge-only failures without a deterministic payload remain review evidence and cannot be promoted as golden test cases through this command.

## Promotion procedure

From the repository root, inspect the candidate JSONL record and verify the proposed regression case against the deterministic policy and its expected behaviour. Then explicitly approve it:

```bash
python -m evals.promote_candidate \
  --candidate-id 'SPEC-05::SECURITY_GUARDRAIL_BLOCK::<fingerprint>' \
  --reviewer 'reviewer-id' \
  --review-note 'Verified against the configured policy and accepted as regression coverage.' \
  --approve
```

The command requires an explicit `--approve` flag, reviewer identity and non-empty review note. It appends the scrubbed payload and provenance to the golden dataset and marks the source candidate as `PROMOTED`. A candidate cannot be promoted twice.

Do not use a real subscriber identifier as the reviewer identity. Review notes should not contain secrets or personal data.

## CI scope

The evaluation unit-test workflow compiles the evaluation modules and tests:
- Tier-2 judge failure handling and response validation.
- Candidate harvesting, isolation from the golden dataset and deduplication.
- Runtime observation persistence and subscriber masking.
- Promotion approval requirements, audit metadata, duplicate prevention and malformed input handling.

CI validates the lifecycle code with temporary test files. It does not run the full ADK E2E flow, connect to live OSS/BSS, or establish regulatory compliance.
