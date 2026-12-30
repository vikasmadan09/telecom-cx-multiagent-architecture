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
