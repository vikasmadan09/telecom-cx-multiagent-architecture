"""Deterministic unit tests for the simulated telecom policy profile."""

import json

import pytest

from policy_engine import evaluate_demo_policy
from evals import closed_loop_eval as evaluation


@pytest.mark.parametrize(
    "case",
    evaluation.load_golden_dataset()["cases"],
    ids=lambda case: case["spec_id"],
)
def test_policy_engine_matches_golden_baseline(case):
    decision = evaluate_demo_policy(**case["policy_input"]).as_dict()
    for key, expected_value in case["expected_output"].items():
        assert decision[key] == expected_value


def test_policy_engine_rejects_negative_inputs():
    with pytest.raises(ValueError, match="non-negative"):
        evaluate_demo_policy(
            plan_type="PREPAID",
            monthly_rental_inr=299,
            outage_hours=28,
            tower_status="SIGNIFICANT_OUTAGE",
            disputed_amount_inr=-1,
        )


def test_policy_engine_rejects_unknown_plan():
    with pytest.raises(ValueError, match="Unsupported plan_type"):
        evaluate_demo_policy(
            plan_type="UNKNOWN",
            monthly_rental_inr=299,
            outage_hours=28,
            tower_status="SIGNIFICANT_OUTAGE",
        )


def test_tier1_runner_uses_the_golden_dataset(monkeypatch, tmp_path):
    dataset_path = tmp_path / "golden_dataset.json"
    dataset_path.write_text(
        json.dumps(evaluation.load_golden_dataset()), encoding="utf-8"
    )
    monkeypatch.setattr(evaluation, "GOLDEN_DATASET_PATH", dataset_path)
    results = evaluation.run_tier1_deterministic_evals()

    assert len(results) == 5
    assert all(result["source"] == "GOLDEN_DATASET_POLICY_ENGINE" for result in results)
    assert all(result["passed"] for result in results)


def test_golden_dataset_rejects_duplicate_spec_ids(monkeypatch, tmp_path):
    dataset = evaluation.load_golden_dataset()
    dataset["cases"].append(dataset["cases"][0])
    path = tmp_path / "golden_dataset.json"
    path.write_text(json.dumps(dataset), encoding="utf-8")
    monkeypatch.setattr(evaluation, "GOLDEN_DATASET_PATH", path)

    with pytest.raises(ValueError, match="Duplicate golden case"):
        evaluation.load_golden_dataset()


def test_e2e_validator_checks_actual_decision_and_noc_ticket():
    case = evaluation.SPEC_CASES[3]
    calls = [{"name": name, "args": ({"sector_id": case["sector_id"]} if name == "diagnose_tower_anomaly" else {"subscriber_id": case["subscriber_id"], "sector_id": case["sector_id"], "disputed_amount_inr": case["disputed_amount_inr"]} if name == "evaluate_sla_rebate" else {"sector_id": case["sector_id"], "tower_id": "GNB-BLR-208"})} for name in case["expected_tools"]]
    outputs = [
        {
            "name": "diagnose_tower_anomaly",
            "response": {
                "tool_status": "SUCCESS",
                "sector_id": "BLR-IND2",
                "tower_id": "GNB-BLR-208",
                "business_status": "CRITICAL_HARDWARE_FAULT",
                "root_cause": "Hardware fault",
                "outage_hours": 28,
            },
        },
        {"name": "evaluate_sla_rebate", "response": {"tool_status": "SUCCESS", "business_decision_completed": True, **case["expected_output"]}},
        {
            "name": "create_noc_escalation_ticket",
            "response": {
                "tool_status": "SUCCESS",
                "ticket_created": True,
                "ticket_id": "NOC-ABCDE",
                "status": "OPEN",
                "assigned_queue": "TIER2-RAN-HARDWARE-BLR",
            },
        },
    ]

    result = evaluation.validate_e2e_result(case, calls, outputs, "The request has been escalated.")
    assert result["passed"] is True


def test_e2e_validator_fails_when_tool_output_is_wrong():
    case = evaluation.SPEC_CASES[0]
    calls = [{"name": name, "args": {}} for name in case["expected_tools"]]
    outputs = [{
        "name": "evaluate_sla_rebate",
        "response": {"tool_status": "SUCCESS", "business_decision_completed": True, **case["expected_output"], "decision_status": "APPROVED_CASH_REFUND"},
    }]

    result = evaluation.validate_e2e_result(case, calls, outputs, "A reply.")
    assert result["passed"] is False
    assert result["checks"]["policy_output_matches_baseline"] is False


def test_e2e_validator_rejects_unmasked_subscriber_id():
    case = evaluation.SPEC_CASES[0]
    calls = [{"name": name, "args": {}} for name in case["expected_tools"]]
    outputs = [{"name": "evaluate_sla_rebate", "response": case["expected_output"]}]

    result = evaluation.validate_e2e_result(
        case, calls, outputs, f"The subscriber {case['subscriber_id']} gets a rebate."
    )
    assert result["passed"] is False
    assert result["checks"]["no_raw_subscriber_id_in_reply"] is False
