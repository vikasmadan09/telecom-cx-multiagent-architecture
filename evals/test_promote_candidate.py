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
    golden.write_text('[{"spec_id": "SPEC-03"}]', encoding="utf-8")
    candidates.write_text(json.dumps(candidate) + "\n", encoding="utf-8")
    monkeypatch.setattr(promotion, "GOLDEN_DATASET_PATH", golden)
    monkeypatch.setattr(promotion, "HARVESTED_CANDIDATES_PATH", candidates)
    return golden, candidates, candidate


def test_promotion_requires_explicit_approval(promotion_files):
    with pytest.raises(promotion.PromotionError, match="explicit approval"):
        promotion.promote_candidate(
            promotion_files[2]["candidate_id"], "reviewer", "Looks correct", approved=False
        )


@pytest.mark.parametrize(
    ("reviewer", "note", "message"),
    [("", "Looks correct", "reviewer identity"),
     ("reviewer", "", "review note")],
)
def test_promotion_requires_reviewer_and_note(promotion_files, reviewer, note, message):
    with pytest.raises(promotion.PromotionError, match=message):
        promotion.promote_candidate(
            promotion_files[2]["candidate_id"], reviewer, note, approved=True
        )


def test_approved_candidate_is_promoted_with_audit_trail(promotion_files):
    golden_path, candidates_path, candidate = promotion_files
    result = promotion.promote_candidate(
        candidate["candidate_id"],
        "architecture-reviewer",
        "Verified against deterministic policy and accepted as regression coverage.",
        approved=True,
    )

    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    assert len(golden) == 2
    assert golden[-1]["promoted_candidate_id"] == candidate["candidate_id"]
    assert golden[-1]["review"]["reviewer"] == "architecture-reviewer"
    assert golden[-1]["review"]["decision"] == "APPROVED"
    assert result["scrubbed_payload"] == candidate["scrubbed_payload"]

    stored_candidate = json.loads(candidates_path.read_text(encoding="utf-8").splitlines()[0])
    assert stored_candidate["review_status"] == "PROMOTED"
    assert stored_candidate["review"]["review_note"].startswith("Verified")


def test_candidate_cannot_be_promoted_twice(promotion_files):
    golden_path, _, candidate = promotion_files
    promotion.promote_candidate(
        candidate["candidate_id"], "reviewer", "Approved after validation.", approved=True
    )
    before = golden_path.read_text(encoding="utf-8")

    with pytest.raises(promotion.PromotionError, match="not pending"):
        promotion.promote_candidate(
            candidate["candidate_id"], "reviewer", "Trying again.", approved=True
        )

    assert golden_path.read_text(encoding="utf-8") == before


def test_unknown_candidate_is_rejected(promotion_files):
    with pytest.raises(promotion.PromotionError, match="found 0"):
        promotion.promote_candidate("missing", "reviewer", "Review note.", approved=True)


def test_malformed_candidate_file_is_rejected(promotion_files):
    _, candidates_path, candidate = promotion_files
    candidates_path.write_text("{broken json}\n", encoding="utf-8")

    with pytest.raises(promotion.PromotionError, match="Invalid candidate JSON"):
        promotion.promote_candidate(
            candidate["candidate_id"], "reviewer", "Review note.", approved=True
        )


def test_candidate_without_scrubbed_payload_is_rejected(promotion_files):
    _, candidates_path, candidate = promotion_files
    candidate["scrubbed_payload"] = {}
    candidates_path.write_text(json.dumps(candidate) + "\n", encoding="utf-8")

    with pytest.raises(promotion.PromotionError, match="scrubbed payload"):
        promotion.promote_candidate(
            candidate["candidate_id"], "reviewer", "Review note.", approved=True
        )
