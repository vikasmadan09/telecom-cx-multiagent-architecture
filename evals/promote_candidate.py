"""Human-reviewed promotion of harvested evaluation candidates into the golden dataset."""

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DATASET_PATH = REPO_ROOT / "evals" / "golden_dataset.json"
HARVESTED_CANDIDATES_PATH = REPO_ROOT / "evals" / "harvested_candidates.jsonl"


class PromotionError(ValueError):
    """Raised when a candidate cannot safely be promoted."""


def promote_candidate(
    candidate_id: str,
    reviewer: str,
    review_note: str,
    *,
    approved: bool,
) -> dict:
    """Promote one pending candidate only after an explicit human approval."""
    if not approved:
        raise PromotionError("Promotion requires explicit approval.")
    if not reviewer.strip():
        raise PromotionError("A reviewer identity is required.")
    if not review_note.strip():
        raise PromotionError("A review note is required.")
    if not HARVESTED_CANDIDATES_PATH.exists():
        raise PromotionError("No harvested candidate file exists.")

    candidates = []
    with HARVESTED_CANDIDATES_PATH.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                candidates.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise PromotionError(
                    f"Invalid candidate JSON on line {line_number}."
                ) from exc

    matches = [item for item in candidates if item.get("candidate_id") == candidate_id]
    if len(matches) != 1:
        raise PromotionError(
            f"Expected exactly one candidate with ID {candidate_id!r}; found {len(matches)}."
        )
    candidate = matches[0]
    if candidate.get("review_status") != "PENDING_REVIEW":
        raise PromotionError("Candidate is not pending review.")

    payload = candidate.get("scrubbed_payload")
    if not isinstance(payload, dict) or not payload:
        raise PromotionError("Candidate has no valid scrubbed payload to promote.")

    if GOLDEN_DATASET_PATH.exists():
        golden = json.loads(GOLDEN_DATASET_PATH.read_text(encoding="utf-8"))
    else:
        golden = []
    if not isinstance(golden, list):
        raise PromotionError("Golden dataset must contain a JSON array.")

    if any(item.get("promoted_candidate_id") == candidate_id for item in golden):
        raise PromotionError("Candidate has already been promoted.")

    promoted = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "spec_id": candidate.get("spec_id"),
        "category": candidate.get("category"),
        "learned_rule": candidate.get("learned_rule", ""),
        "scrubbed_payload": payload,
        "promoted_candidate_id": candidate_id,
        "review": {
            "decision": "APPROVED",
            "reviewer": reviewer.strip(),
            "review_note": review_note.strip(),
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        },
    }
    golden.append(promoted)
    GOLDEN_DATASET_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Replace atomically so an interrupted write cannot leave a truncated baseline.
    fd, temp_name = tempfile.mkstemp(
        prefix="golden_dataset.", suffix=".tmp", dir=str(GOLDEN_DATASET_PATH.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(golden, stream, indent=2)
            stream.write("\n")
        os.replace(temp_name, GOLDEN_DATASET_PATH)
    except Exception:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise

    # Mark the source candidate as promoted, preserving the original evidence and review trail.
    for item in candidates:
        if item.get("candidate_id") == candidate_id:
            item["review_status"] = "PROMOTED"
            item["review"] = promoted["review"]

    fd, candidate_temp_name = tempfile.mkstemp(
        prefix="harvested_candidates.", suffix=".tmp",
        dir=str(HARVESTED_CANDIDATES_PATH.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            for item in candidates:
                stream.write(json.dumps(item) + "\n")
        os.replace(candidate_temp_name, HARVESTED_CANDIDATES_PATH)
    except Exception:
        if os.path.exists(candidate_temp_name):
            os.unlink(candidate_temp_name)
        raise

    return promoted


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Promote a harvested candidate after human review."
    )
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--review-note", required=True)
    parser.add_argument("--approve", action="store_true")
    args = parser.parse_args()

    promoted = promote_candidate(
        args.candidate_id,
        args.reviewer,
        args.review_note,
        approved=args.approve,
    )
    print(json.dumps(promoted, indent=2))


if __name__ == "__main__":
    main()
