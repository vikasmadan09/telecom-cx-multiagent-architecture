"""Human-reviewed promotion of evidence into the versioned golden dataset."""

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DATASET_PATH = REPO_ROOT / "evals" / "golden_dataset.json"
HARVESTED_CANDIDATES_PATH = REPO_ROOT / "evals" / "harvested_candidates.jsonl"

REQUIRED_CASE_FIELDS = {
    "spec_id", "description", "category", "prompt", "input_payload",
    "policy_input", "expected_output", "expected_tools",
}


class PromotionError(ValueError):
    """Raised when a candidate cannot safely be promoted."""


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temp_name, path)
    except Exception:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def _validate_approved_case(approved_case: dict) -> None:
    if not isinstance(approved_case, dict) or not REQUIRED_CASE_FIELDS.issubset(approved_case):
        raise PromotionError("Approved case is missing required schema-v2 fields.")
    if not isinstance(approved_case["input_payload"], dict):
        raise PromotionError("Approved case input_payload must be an object.")
    if not isinstance(approved_case["policy_input"], dict):
        raise PromotionError("Approved case policy_input must be an object.")
    if not isinstance(approved_case["expected_output"], dict):
        raise PromotionError("Approved case expected_output must be an object.")
    if not isinstance(approved_case["expected_tools"], list) or not approved_case["expected_tools"]:
        raise PromotionError("Approved case expected_tools must be a non-empty list.")
    if not isinstance(approved_case["spec_id"], str) or not approved_case["spec_id"].strip():
        raise PromotionError("Approved case spec_id is required.")


def promote_candidate(
    candidate_id: str,
    reviewer: str,
    review_note: str,
    approved_case: dict,
    *,
    approved: bool,
) -> dict:
    """Promote a pending evidence record with a separately authored approved case.

    Golden dataset write is performed first with candidate provenance. If the
    candidate status write fails, a retry detects the provenance entry and
    completes the status update without duplicating the baseline case.
    """
    if not approved:
        raise PromotionError("Promotion requires explicit approval.")
    if not reviewer.strip():
        raise PromotionError("A reviewer identity is required.")
    if not review_note.strip():
        raise PromotionError("A review note is required.")
    _validate_approved_case(approved_case)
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

    if not isinstance(candidate.get("scrubbed_payload"), dict) or not candidate["scrubbed_payload"]:
        raise PromotionError("Candidate has no valid scrubbed evidence payload.")

    dataset = (
        json.loads(GOLDEN_DATASET_PATH.read_text(encoding="utf-8"))
        if GOLDEN_DATASET_PATH.exists()
        else {"schema_version": 2, "policy_profile": "SIMULATED_DEMO_POLICY_V1", "cases": []}
    )
    if not isinstance(dataset, dict) or dataset.get("schema_version") != 2:
        raise PromotionError("Golden dataset must use schema_version 2.")
    cases = dataset.get("cases")
    if not isinstance(cases, list):
        raise PromotionError("Golden dataset cases must be a JSON array.")

    existing = [
        case for case in cases
        if case.get("promotion", {}).get("candidate_id") == candidate_id
    ]
    if existing:
        promoted_case = existing[0]
        if candidate.get("review_status") == "PENDING_REVIEW":
            candidate["review_status"] = "PROMOTED"
            candidate["review"] = promoted_case.get("promotion", {})
            _atomic_write(
                HARVESTED_CANDIDATES_PATH,
                "".join(json.dumps(item) + "\n" for item in candidates),
            )
        return promoted_case

    if candidate.get("review_status") != "PENDING_REVIEW":
        raise PromotionError("Candidate is not pending review.")
    if any(case.get("spec_id") == approved_case["spec_id"] for case in cases):
        raise PromotionError("A golden case with this spec_id already exists.")

    reviewed_at = datetime.now(timezone.utc).isoformat()
    promoted_case = dict(approved_case)
    promoted_case["promotion"] = {
        "candidate_id": candidate_id,
        "decision": "APPROVED",
        "reviewer": reviewer.strip(),
        "review_note": review_note.strip(),
        "reviewed_at": reviewed_at,
    }
    cases.append(promoted_case)
    _atomic_write(GOLDEN_DATASET_PATH, json.dumps(dataset, indent=2) + "\n")

    candidate["review_status"] = "PROMOTED"
    candidate["review"] = promoted_case["promotion"]
    _atomic_write(
        HARVESTED_CANDIDATES_PATH,
        "".join(json.dumps(item) + "\n" for item in candidates),
    )
    return promoted_case


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Promote a harvested candidate after human review."
    )
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--review-note", required=True)
    parser.add_argument("--approved-case-file", required=True)
    parser.add_argument("--approve", action="store_true")
    args = parser.parse_args()

    try:
        approved_case = json.loads(Path(args.approved_case_file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Unable to read approved case JSON: {exc}") from exc

    promoted = promote_candidate(
        args.candidate_id,
        args.reviewer,
        args.review_note,
        approved_case,
        approved=args.approve,
    )
    print(json.dumps(promoted, indent=2))


if __name__ == "__main__":
    main()
