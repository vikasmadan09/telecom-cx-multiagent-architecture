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
