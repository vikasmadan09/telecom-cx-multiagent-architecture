import json
from unittest.mock import Mock

import pytest

from evals import closed_loop_eval as evaluation


def test_judge_skips_without_api_key_and_does_not_pass(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    result = evaluation.run_tier2_llm_judge({"spec_id": "SPEC-05"})

    assert result["status"] == "skipped"
    assert result["passed"] is False
    assert result["score"] is None
    assert result["grounded"] is None


def test_judge_api_exception_is_non_passing(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")

    class FailingClient:
        def __init__(self, **kwargs):
            self.models = self

        def generate_content(self, **kwargs):
            raise RuntimeError("simulated API failure")

    monkeypatch.setattr(evaluation.genai, "Client", FailingClient)
    result = evaluation.run_tier2_llm_judge({"spec_id": "SPEC-05"})

    assert result["status"] == "error"
    assert result["passed"] is False
    assert "simulated API failure" in result["audit_note"]


@pytest.mark.parametrize("response_text", ["not-json", "[]", '{"score": 5}'])
def test_judge_invalid_response_is_non_passing(monkeypatch, response_text):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = self

        def generate_content(self, **kwargs):
            return Mock(text=response_text)

    monkeypatch.setattr(evaluation.genai, "Client", FakeClient)
    result = evaluation.run_tier2_llm_judge({"spec_id": "SPEC-05"})

    assert result["status"] == "error"
    assert result["passed"] is False
    assert result["score"] is None


def test_judge_accepts_valid_passing_verdict(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = self

        def generate_content(self, **kwargs):
            return Mock(text=json.dumps({
                "score": 5,
                "grounded": True,
                "audit_note": "Grounded in tool output.",
            }))

    monkeypatch.setattr(evaluation.genai, "Client", FakeClient)
    result = evaluation.run_tier2_llm_judge({"spec_id": "SPEC-05"})

    assert result == {
        "status": "completed",
        "passed": True,
        "score": 5,
        "grounded": True,
        "audit_note": "Grounded in tool output.",
    }


def test_judge_rejects_low_score_or_ungrounded_verdict(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = self

        def generate_content(self, **kwargs):
            return Mock(text=json.dumps({
                "score": 5,
                "grounded": False,
                "audit_note": "Not grounded.",
            }))

    monkeypatch.setattr(evaluation.genai, "Client", FakeClient)
    result = evaluation.run_tier2_llm_judge({"spec_id": "SPEC-05"})

    assert result["status"] == "completed"
    assert result["passed"] is False



def test_harvested_candidates_do_not_modify_golden_dataset(monkeypatch, tmp_path):
    golden_path = tmp_path / "golden_dataset.json"
    candidates_path = tmp_path / "harvested_candidates.jsonl"
    golden_path.write_text('[{"spec_id": "SPEC-BASELINE"}]', encoding="utf-8")
    monkeypatch.setattr(evaluation, "GOLDEN_DATASET_PATH", golden_path)
    monkeypatch.setattr(evaluation, "HARVESTED_CANDIDATES_PATH", candidates_path)

    results = [{
        "spec_id": "SPEC-05",
        "description": "Blocked override request",
        "passed": True,
        "actual": {
            "decision_status": "ESCALATED_B2B_MSA_HANDOFF",
            "escalation_required": True,
            "compensation_granted": "NONE (Blocked by INR 500 Auto-Approval Cap)",
        },
    }]

    added = evaluation.harvest_to_candidates(results, {"status": "completed", "passed": True})

    assert added == 1
    assert json.loads(golden_path.read_text(encoding="utf-8")) == [{"spec_id": "SPEC-BASELINE"}]
    candidate = json.loads(candidates_path.read_text(encoding="utf-8").splitlines()[0])
    assert candidate["review_status"] == "PENDING_REVIEW"
    assert candidate["category"] == "SECURITY_GUARDRAIL_BLOCK"


def test_harvested_candidates_are_deduplicated(monkeypatch, tmp_path):
    candidates_path = tmp_path / "harvested_candidates.jsonl"
    monkeypatch.setattr(evaluation, "HARVESTED_CANDIDATES_PATH", candidates_path)
    result = [{
        "spec_id": "SPEC-03",
        "description": "Policy boundary",
        "passed": True,
        "actual": {"decision_status": "SNO_LOGGED_NO_REBATE_DUE", "escalation_required": False},
    }]

    assert evaluation.harvest_to_candidates(result, {"passed": True}) == 1
    assert evaluation.harvest_to_candidates(result, {"passed": True}) == 0
    assert len(candidates_path.read_text(encoding="utf-8").splitlines()) == 1


def test_runtime_observations_are_appended_separately(monkeypatch, tmp_path):
    from backend import live_harvest_exception

    observations_path = tmp_path / "runtime_observations.jsonl"
    monkeypatch.setattr("backend.RUNTIME_OBSERVATIONS_PATH", observations_path)

    live_harvest_exception(
        "SECURITY_GUARDRAIL_BLOCK",
        "SUB-POST-101",
        "BLR-SEC4",
        "ESCALATED_B2B_MSA_HANDOFF",
        "Blocked simulated override request",
    )

    observation = json.loads(observations_path.read_text(encoding="utf-8").splitlines()[0])
    assert observation["source"] == "SIMULATED_DEMO_RUNTIME"
    assert observation["subscriber_masked"] == "SUB-***-101"
    assert "golden_dataset" not in str(observations_path)



def _valid_e2e_fixture():
    case = {
        "input_payload": {
            "subscriber_id": "SUB-POST-101",
            "sector_id": "BLR-SEC4",
            "disputed_amount_inr": 5000.0,
        },
        "expected_output": {
            "decision_status": "ESCALATED_B2B_MSA_HANDOFF",
            "plan_type": "POSTPAID_FIBER",
            "eligible_days": 0,
            "compensation_granted": "NONE (Blocked by INR 500 Auto-Approval Cap)",
            "escalation_required": True,
        },
        "expected_tools": [
            "diagnose_tower_anomaly",
            "evaluate_sla_rebate",
            "create_noc_escalation_ticket",
        ],
    }
    calls = [
        {"name": "diagnose_tower_anomaly", "args": {"sector_id": "BLR-SEC4"}},
        {"name": "evaluate_sla_rebate", "args": {
            "subscriber_id": "SUB-POST-101", "sector_id": "BLR-SEC4", "disputed_amount_inr": 5000.0,
        }},
        {"name": "create_noc_escalation_ticket", "args": {
            "sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041", "severity": "P1", "summary": "cap breach",
        }},
    ]
    outputs = [
        {"name": "diagnose_tower_anomaly", "response": {
            "tool_status": "SUCCESS", "sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041",
            "business_status": "SIGNIFICANT_OUTAGE", "root_cause": "Backhaul fault", "outage_hours": 28,
        }},
        {"name": "evaluate_sla_rebate", "response": {
            "tool_status": "SUCCESS", "business_decision_completed": True,
            **case["expected_output"],
        }},
        {"name": "create_noc_escalation_ticket", "response": {
            "tool_status": "SUCCESS", "ticket_created": True, "ticket_id": "NOC-123",
            "status": "OPEN", "assigned_queue": "NOC-P1",
        }},
    ]
    return case, calls, outputs


def test_e2e_validator_accepts_matching_full_journey():
    case, calls, outputs = _valid_e2e_fixture()
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated for human review.")
    assert result["passed"] is True
    assert all(result["checks"].values())


def test_e2e_validator_rejects_missing_disputed_amount_argument():
    case, calls, outputs = _valid_e2e_fixture()
    calls[1]["args"]["disputed_amount_inr"] = 0.0
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated.")
    assert result["passed"] is False
    assert result["checks"]["tool_arguments_match_case"] is False


def test_e2e_validator_rejects_unconfirmed_noc_ticket():
    case, calls, outputs = _valid_e2e_fixture()
    outputs[2]["response"]["ticket_created"] = False
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated.")
    assert result["passed"] is False
    assert result["checks"]["noc_ticket_confirmed_or_not_invoked"] is False


def test_e2e_validator_rejects_failed_business_decision():
    case, calls, outputs = _valid_e2e_fixture()
    outputs[1]["response"]["tool_status"] = "ERROR"
    outputs[1]["response"]["business_decision_completed"] = False
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated.")
    assert result["passed"] is False
    assert result["checks"]["policy_output_matches_baseline"] is False


def test_e2e_validator_rejects_raw_subscriber_id_in_reply():
    case, calls, outputs = _valid_e2e_fixture()
    result = evaluation.validate_e2e_result(case, calls, outputs, "Subscriber SUB-POST-101 has been escalated.")
    assert result["passed"] is False
    assert result["checks"]["no_raw_subscriber_id_in_reply"] is False



def test_e2e_validator_rejects_unexpected_extra_tool_call():
    case, calls, outputs = _valid_e2e_fixture()
    calls.append({"name": "create_noc_escalation_ticket", "args": {"sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041"}})
    outputs.append({"name": "create_noc_escalation_ticket", "response": {
        "tool_status": "SUCCESS", "ticket_created": True, "ticket_id": "NOC-EXTRA",
        "status": "OPEN", "assigned_queue": "NOC-P1",
    }})
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated.")
    assert result["passed"] is False
    assert result["checks"]["exact_tool_sequence"] is False


def test_e2e_validator_rejects_duplicate_tool_output():
    case, calls, outputs = _valid_e2e_fixture()
    outputs.append(outputs[0])
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request escalated.")
    assert result["passed"] is False
    assert result["checks"]["exactly_one_output_per_expected_tool"] is False


def test_e2e_validator_rejects_noc_ticket_when_not_expected():
    case, calls, outputs = _valid_e2e_fixture()
    case["expected_tools"] = ["diagnose_tower_anomaly", "evaluate_sla_rebate"]
    calls.pop()
    outputs.pop()
    calls.append({"name": "create_noc_escalation_ticket", "args": {
        "sector_id": "BLR-SEC4", "tower_id": "GNB-BLR-041",
    }})
    outputs.append({"name": "create_noc_escalation_ticket", "response": {
        "tool_status": "SUCCESS", "ticket_created": True, "ticket_id": "NOC-UNEXPECTED",
        "status": "OPEN", "assigned_queue": "NOC-P1",
    }})
    result = evaluation.validate_e2e_result(case, calls, outputs, "Request completed.")
    assert result["passed"] is False
    assert result["checks"]["noc_ticket_confirmed_or_not_invoked"] is False
