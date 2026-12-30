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


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temp_name, path)
    except Exception:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def promote_candidate(
    candidate_id: str,
    reviewer: str,
    review_note: str,
    *,
    approved: bool,
) -> dict:
    """Promote with recoverable two-file semantics and explicit human approval.

    The two JSON files cannot be committed atomically together. The golden entry
    is written first with a stable candidate ID; retries detect that entry and
    finish marking the source candidate PROMOTED without duplicating the baseline.
    """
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
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PromotionError(f"Invalid candidate JSON on line {line_number}.") from exc
            if not isinstance(item, dict):
                raise PromotionError(f"Candidate on line {line_number} must be a JSON object.")
            candidates.append(item)

    matches = [item for item in candidates if item.get("candidate_id") == candidate_id]
    if len(matches) != 1:
        raise PromotionError(
            f"Expected exactly one candidate with ID {candidate_id!r}; found {len(matches)}."
        )
    candidate = matches[0]

    golden = json.loads(GOLDEN_DATASET_PATH.read_text(encoding="utf-8")) if GOLDEN_DATASET_PATH.exists() else []
    if not isinstance(golden, list):
        raise PromotionError("Golden dataset must contain a JSON array.")
    existing = [item for item in golden if item.get("promoted_candidate_id") == candidate_id]

    if existing:
        promoted = existing[0]
        # Recovery path: golden write succeeded previously, but candidate status write did not.
        if candidate.get("review_status") == "PENDING_REVIEW":
            candidate["review_status"] = "PROMOTED"
            candidate["review"] = promoted.get("review", {})
            _atomic_write(
                HARVESTED_CANDIDATES_PATH,
                "".join(json.dumps(item) + "\n" for item in candidates),
            )
        return promoted

    if candidate.get("review_status") != "PENDING_REVIEW":
        raise PromotionError("Candidate is not pending review.")
    payload = candidate.get("scrubbed_payload")
    if not isinstance(payload, dict) or not payload:
        raise PromotionError("Candidate has no valid scrubbed payload to promote.")

    reviewed_at = datetime.now(timezone.utc).isoformat()
    promoted = {
        "timestamp": reviewed_at,
        "spec_id": candidate.get("spec_id"),
        "category": candidate.get("category"),
        "learned_rule": candidate.get("learned_rule", ""),
        "scrubbed_payload": payload,
        "promoted_candidate_id": candidate_id,
        "review": {
            "decision": "APPROVED",
            "reviewer": reviewer.strip(),
            "review_note": review_note.strip(),
            "reviewed_at": reviewed_at,
        },
    }
    golden.append(promoted)
    _atomic_write(GOLDEN_DATASET_PATH, json.dumps(golden, indent=2) + "\n")

    candidate["review_status"] = "PROMOTED"
    candidate["review"] = promoted["review"]
    _atomic_write(
        HARVESTED_CANDIDATES_PATH,
        "".join(json.dumps(item) + "\n" for item in candidates),
    )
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
