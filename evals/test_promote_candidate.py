import json

import pytest

from evals import promote_candidate as promotion


@pytest.fixture
def promotion_files(tmp_path, monkeypatch):
    golden = tmp_path / "golden_dataset.json"
    candidates = tmp_path / "harvested_candidates.jsonl"
    candidate = {
        "candidate_id": "SPEC-05::SECURITY_GUARDRAIL_BLOCK::abc123",
        "timestamp": "2026-12-30T10:00:00+00:00",
        "source": "TIER1_DETERMINISTIC_EVALUATION",
        "spec_id": "SPEC-05",
        "category": "SECURITY_GUARDRAIL_BLOCK",
        "review_status": "PENDING_REVIEW",
        "learned_rule": "Block requests above the configured automated approval cap.",
        "scrubbed_payload": {"decision_status": "ESCALATED", "escalation_required": True},
    }
    golden.write_text(json.dumps({
        "schema_version": 2,
        "policy_profile": "SIMULATED_DEMO_POLICY_V1",
        "cases": [{"spec_id": "SPEC-03"}],
    }), encoding="utf-8")
    candidates.write_text(json.dumps(candidate) + "\n", encoding="utf-8")
    monkeypatch.setattr(promotion, "GOLDEN_DATASET_PATH", golden)
    monkeypatch.setattr(promotion, "HARVESTED_CANDIDATES_PATH", candidates)
    approved_case = {
        "spec_id": "SPEC-06",
        "description": "Reviewed scenario",
        "category": "BASELINE_POLICY_CASE",
        "prompt": "Run a reviewed synthetic scenario.",
        "input_payload": {"subscriber_id": "SUB-***-101", "sector_id": "BLR-SEC4"},
        "policy_input": {
            "plan_type": "POSTPAID_FIBER",
            "monthly_rental_inr": 1500,
            "outage_hours": 28,
            "tower_status": "SIGNIFICANT_OUTAGE",
        },
        "expected_output": {
            "decision_status": "APPROVED_NEXT_BILL_REBATE",
            "plan_type": "POSTPAID_FIBER",
            "eligible_days": 1,
            "compensation_granted": "INR 50.00 Proportional Rental Rebate on Next Monthly Bill",
            "escalation_required": False,
        },
        "expected_tools": ["diagnose_tower_anomaly", "evaluate_sla_rebate"],
    }
    return golden, candidates, candidate, approved_case


def _promote(files, **overrides):
    golden, candidates, candidate, approved_case = files
    args = {
        "candidate_id": candidate["candidate_id"],
        "reviewer": "architecture-reviewer",
        "review_note": "Verified against deterministic policy and accepted as regression coverage.",
        "approved_case": approved_case,
        "approved": True,
    }
    args.update(overrides)
    return promotion.promote_candidate(**args)


def test_promotion_requires_explicit_approval(promotion_files):
    with pytest.raises(promotion.PromotionError, match="explicit approval"):
        _promote(promotion_files, approved=False)


@pytest.mark.parametrize(
    ("reviewer", "note", "message"),
    [("", "Looks correct", "reviewer identity"), ("reviewer", "", "review note")],
)
def test_promotion_requires_reviewer_and_note(promotion_files, reviewer, note, message):
    with pytest.raises(promotion.PromotionError, match=message):
        _promote(promotion_files, reviewer=reviewer, review_note=note)


def test_promotion_requires_complete_human_authored_case(promotion_files):
    with pytest.raises(promotion.PromotionError, match="schema-v2"):
        _promote(promotion_files, approved_case={"spec_id": "SPEC-06"})


def test_approved_candidate_is_promoted_with_audit_trail(promotion_files):
    golden_path, candidates_path, candidate, approved_case = promotion_files
    result = _promote(promotion_files)

    dataset = json.loads(golden_path.read_text(encoding="utf-8"))
    assert dataset["schema_version"] == 2
    assert len(dataset["cases"]) == 2
    assert dataset["cases"][-1]["spec_id"] == "SPEC-06"
    assert dataset["cases"][-1]["promotion"]["candidate_id"] == candidate["candidate_id"]
    assert dataset["cases"][-1]["promotion"]["reviewer"] == "architecture-reviewer"
    assert result["expected_output"] == approved_case["expected_output"]

    stored_candidate = json.loads(candidates_path.read_text(encoding="utf-8").splitlines()[0])
    assert stored_candidate["review_status"] == "PROMOTED"
    assert stored_candidate["review"]["review_note"].startswith("Verified")


def test_candidate_promotion_retry_is_idempotent(promotion_files):
    golden_path, candidates_path, _, _ = promotion_files
    first = _promote(promotion_files)
    before = json.loads(golden_path.read_text(encoding="utf-8"))

    # Simulate a crash after the golden dataset write but before candidate status update.
    records = [
        json.loads(line)
        for line in candidates_path.read_text(encoding="utf-8").splitlines()
    ]
    records[0]["review_status"] = "PENDING_REVIEW"
    records[0].pop("review", None)
    candidates_path.write_text(
        "".join(json.dumps(item) + "\\n" for item in records),
        encoding="utf-8",
    )

    retry = _promote(promotion_files)
    after = json.loads(golden_path.read_text(encoding="utf-8"))
    stored_candidate = json.loads(
        candidates_path.read_text(encoding="utf-8").splitlines()[0]
    )

    assert retry == first
    assert len(after["cases"]) == len(before["cases"])
    assert stored_candidate["review_status"] == "PROMOTED"


def test_unknown_candidate_is_rejected(promotion_files):
    with pytest.raises(promotion.PromotionError, match="found 0"):
        _promote(promotion_files, candidate_id="missing")


def test_malformed_candidate_file_is_rejected(promotion_files):
    _, candidates_path, _, _ = promotion_files
    candidates_path.write_text("{broken json}\n", encoding="utf-8")
    with pytest.raises(promotion.PromotionError, match="Invalid candidate JSON"):
        _promote(promotion_files)


def test_candidate_without_scrubbed_payload_is_rejected(promotion_files):
    _, candidates_path, candidate, _ = promotion_files
    candidate["scrubbed_payload"] = {}
    candidates_path.write_text(json.dumps(candidate) + "\n", encoding="utf-8")
    with pytest.raises(promotion.PromotionError, match="scrubbed evidence"):
        _promote(promotion_files)


def test_recovery_finishes_candidate_status_after_golden_write(promotion_files):
    golden_path, candidates_path, candidate, approved_case = promotion_files
    dataset = json.loads(golden_path.read_text(encoding="utf-8"))
    approved_case["promotion"] = {
        "candidate_id": candidate["candidate_id"],
        "decision": "APPROVED",
        "reviewer": "architecture-reviewer",
        "review_note": "Previously approved.",
        "reviewed_at": "2026-12-30T10:00:00+00:00",
    }
    dataset["cases"].append(approved_case)
    golden_path.write_text(json.dumps(dataset), encoding="utf-8")

    result = _promote(promotion_files)
    stored = json.loads(candidates_path.read_text(encoding="utf-8").splitlines()[0])
    assert result["spec_id"] == "SPEC-06"
    assert stored["review_status"] == "PROMOTED"
