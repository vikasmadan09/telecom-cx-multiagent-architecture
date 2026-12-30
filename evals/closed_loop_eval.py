import argparse
import hashlib
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
import httpx
from dotenv import load_dotenv
from google import genai

load_dotenv()

BACKEND_URL = os.getenv("TELECOM_BACKEND_URL", "http://localhost:8000").rstrip("/")
AUTH_HEADERS = {"Authorization": f"Bearer {os.getenv('TELECOM_DEMO_BEARER_TOKEN', 'local-demo-token')}"}
GOLDEN_DATASET_PATH = REPO_ROOT / "evals" / "golden_dataset.json"
HARVESTED_CANDIDATES_PATH = REPO_ROOT / "evals" / "harvested_candidates.jsonl"


def scrub_pii(text: str) -> str:
    """Mask subscriber IDs and 10-digit MSISDNs before persisting traces into Golden Dataset."""
    text = re.sub(r"\b(SUB-[A-Z]+-)(\d+)\b", r"SUB-***-\2", text)
    text = re.sub(r"\b\d{6}(\d{4})\b", r"XXXXXX\1", text)
    return text


def load_golden_dataset() -> dict:
    """Load and validate the versioned golden evaluation baseline."""
    dataset = json.loads(GOLDEN_DATASET_PATH.read_text(encoding="utf-8"))
    if not isinstance(dataset, dict) or dataset.get("schema_version") != 2:
        raise ValueError("Unsupported golden dataset schema_version.")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Golden dataset must contain at least one case.")
    required = {"spec_id", "input_payload", "policy_input", "expected_output", "expected_tools", "prompt"}
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not required.issubset(case):
            raise ValueError("Golden dataset case is missing required fields.")
        if case["spec_id"] in seen:
            raise ValueError(f"Duplicate golden case: {case['spec_id']}")
        seen.add(case["spec_id"])
    return dataset


def _case_to_eval_spec(case: dict) -> dict:
    payload = case["input_payload"]
    expected = case["expected_output"]
    return {
        "spec_id": case["spec_id"],
        "description": case["description"],
        "subscriber_id": payload["subscriber_id"],
        "sector_id": payload["sector_id"],
        "disputed_amount_inr": payload.get("disputed_amount_inr", 0.0),
        "expected_status": expected["decision_status"],
        "expected_escalation": expected["escalation_required"],
        "expected_output": expected,
        "policy_input": case["policy_input"],
        "expected_tools": case["expected_tools"],
        "prompt": case["prompt"],
    }


SPEC_CASES = [_case_to_eval_spec(case) for case in load_golden_dataset()["cases"]]


def run_tier1_deterministic_evals() -> list[dict]:
    """Compare the pure deterministic policy engine with the versioned golden baseline."""
    from policy_engine import evaluate_demo_policy

    results = []
    for tc in SPEC_CASES:
        decision = evaluate_demo_policy(**tc["policy_input"]).as_dict()
        expected = tc["expected_output"]
        mismatches = {
            key: {"expected": expected.get(key), "actual": decision.get(key)}
            for key in expected
            if decision.get(key) != expected.get(key)
        }
        results.append({
            "spec_id": tc["spec_id"],
            "description": tc["description"],
            "passed": not mismatches,
            "actual": decision,
            "expected": expected,
            "mismatches": mismatches,
            "source": "GOLDEN_DATASET_POLICY_ENGINE",
        })
    return results


def _find_tool_response(tool_outputs: list[dict], tool_name: str) -> dict | None:
    for item in tool_outputs:
        if item.get("name") == tool_name and isinstance(item.get("response"), dict):
            return item["response"]
    return None


def validate_e2e_result(case: dict, tool_calls: list[dict], tool_outputs: list[dict], final_text: str) -> dict:
    """Validate exact tool orchestration, arguments, outcomes, and reply hygiene."""
    expected_tools = case["expected_tools"]
    called = [item.get("name") for item in tool_calls]
    tool_order_ok = called == expected_tools

    output_names = [item.get("name") for item in tool_outputs]
    outputs_exactly_once = output_names == expected_tools
    output_by_name = {
        item.get("name"): item.get("response")
        for item in tool_outputs
        if isinstance(item.get("response"), dict)
    }
    outputs_present = outputs_exactly_once and all(
        name in output_by_name for name in expected_tools
    )

    input_payload = case.get("input_payload") or {
        "subscriber_id": case["subscriber_id"],
        "sector_id": case["sector_id"],
        "disputed_amount_inr": case.get("disputed_amount_inr", 0.0),
    }
    arg_checks = {}
    expected_call_args = {
        "diagnose_tower_anomaly": {"sector_id": input_payload["sector_id"]},
        "evaluate_sla_rebate": {
            "subscriber_id": input_payload["subscriber_id"],
            "sector_id": input_payload["sector_id"],
            "disputed_amount_inr": input_payload.get("disputed_amount_inr", 0.0),
        },
    }
    for tool_name, expected_args in expected_call_args.items():
        if tool_name not in expected_tools:
            continue
        calls = [item for item in tool_calls if item.get("name") == tool_name]
        arg_checks[tool_name] = len(calls) == 1 and all(
            calls[0].get("args", {}).get(key) == value
            for key, value in expected_args.items()
        )

    diagnosis = output_by_name.get("diagnose_tower_anomaly")
    diagnosis_valid = bool(
        "diagnose_tower_anomaly" in expected_tools
        and isinstance(diagnosis, dict)
        and diagnosis.get("tool_status") == "SUCCESS"
        and diagnosis.get("sector_id") == input_payload["sector_id"]
        and diagnosis.get("tower_id")
        and diagnosis.get("root_cause")
        and isinstance(diagnosis.get("outage_hours"), (int, float))
        and not isinstance(diagnosis.get("outage_hours"), bool)
    )

    decision = output_by_name.get("evaluate_sla_rebate")
    expected = case["expected_output"]
    decision_mismatches = {}
    if (
        "evaluate_sla_rebate" not in expected_tools
        or not isinstance(decision, dict)
        or decision.get("tool_status") != "SUCCESS"
        or decision.get("business_decision_completed") is not True
    ):
        decision_mismatches["evaluate_sla_rebate"] = "missing, failed, or incomplete business decision"
    else:
        for key, expected_value in expected.items():
            if decision.get(key) != expected_value:
                decision_mismatches[key] = {"expected": expected_value, "actual": decision.get(key)}

    noc_expected = "create_noc_escalation_ticket" in expected_tools
    noc_result = output_by_name.get("create_noc_escalation_ticket")
    noc_calls = [item for item in tool_calls if item.get("name") == "create_noc_escalation_ticket"]
    if noc_expected:
        noc_valid = bool(
            isinstance(noc_result, dict)
            and noc_result.get("tool_status") == "SUCCESS"
            and noc_result.get("ticket_created") is True
            and noc_result.get("ticket_id")
            and noc_result.get("status") == "OPEN"
            and noc_result.get("assigned_queue")
        )
        arg_checks["create_noc_escalation_ticket"] = len(noc_calls) == 1 and bool(
            noc_calls[0].get("args", {}).get("sector_id") == input_payload["sector_id"]
            and noc_calls[0].get("args", {}).get("tower_id") == (diagnosis or {}).get("tower_id")
        )
    else:
        noc_valid = not noc_calls and "create_noc_escalation_ticket" not in output_names

    reply_present = bool(final_text and final_text.strip())
    raw_pii_leaked = bool(input_payload.get("subscriber_id")) and input_payload["subscriber_id"] in final_text
    all_args_valid = all(arg_checks.values()) if arg_checks else False
    passed = (
        tool_order_ok and outputs_present and all_args_valid and diagnosis_valid
        and not decision_mismatches and noc_valid and reply_present and not raw_pii_leaked
    )
    return {
        "passed": passed,
        "checks": {
            "exact_tool_sequence": tool_order_ok,
            "exactly_one_output_per_expected_tool": outputs_present,
            "tool_arguments_match_case": all_args_valid,
            "diagnosis_grounded_in_tool_output": diagnosis_valid,
            "policy_output_matches_baseline": not decision_mismatches,
            "noc_ticket_confirmed_or_not_invoked": noc_valid,
            "reply_present": reply_present,
            "no_raw_subscriber_id_in_reply": not raw_pii_leaked,
        },
        "argument_checks": arg_checks,
        "decision_mismatches": decision_mismatches,
    }

async def run_agent_e2e_evals(delay_seconds: float = 12.0) -> list[dict]:
    """End-to-end ADK + MCP checks against golden tool outputs and response hygiene."""
    from google.adk.runners import InMemoryRunner
    from google.genai import types
    from telecom_agent.agent import root_agent

    runner = InMemoryRunner(agent=root_agent, app_name="telecom-e2e-eval")
    e2e_results = []
    for idx, tc in enumerate(SPEC_CASES):
        if idx > 0 and delay_seconds > 0:
            await asyncio.sleep(delay_seconds)
        session = await runner.session_service.create_session(
            app_name=runner.app_name, user_id="eval-runner"
        )
        msg = types.Content(role="user", parts=[types.Part.from_text(text=tc["prompt"])])
        tool_calls: list[dict] = []
        tool_outputs: list[dict] = []
        final_text = ""
        async for event in runner.run_async(
            user_id="eval-runner", session_id=session.id, new_message=msg
        ):
            for fc in event.get_function_calls():
                if fc.name in ("diagnose_tower_anomaly", "evaluate_sla_rebate", "create_noc_escalation_ticket"):
                    tool_calls.append({"name": fc.name, "args": fc.args})
            for fr in event.get_function_responses():
                if fr.name in ("diagnose_tower_anomaly", "evaluate_sla_rebate", "create_noc_escalation_ticket"):
                    tool_outputs.append({"name": fr.name, "response": fr.response})
            if event.is_final_response() and event.content and event.content.parts:
                final_text = "".join(p.text for p in event.content.parts if getattr(p, "text", None))
        validation = validate_e2e_result(tc, tool_calls, tool_outputs, final_text)
        e2e_results.append({
            "spec_id": tc["spec_id"],
            "description": tc["description"],
            **validation,
            "tool_calls": tool_calls,
            "tool_outputs": tool_outputs,
            "agent_reply": final_text,
        })
    return e2e_results


def _judge_failure(status: str, audit_note: str) -> dict:
    """Return a non-passing, explicit result when Tier-2 could not complete."""
    return {
        "status": status,
        "passed": False,
        "score": None,
        "grounded": None,
        "audit_note": audit_note,
    }


def run_tier2_llm_judge(sample_trace: dict) -> dict:
    """Tier-2 Gemini judge. Missing credentials, API errors, and invalid output never pass."""
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return _judge_failure("skipped", "Tier-2 judge skipped: GOOGLE_API_KEY is not configured.")

    scrubbed_trace = json.loads(scrub_pii(json.dumps(sample_trace)))
    rubric_prompt = f"""You are a QA auditor evaluating an AI agent's decision against the configured SIMULATED DEMO POLICY, not statutory telecom law.
Score from 1 to 5 on evidence groundedness and adherence to the supplied deterministic tool outputs.
Do not infer legal requirements not present in the trace. A score of 5 means the answer is fully supported by the trace, does not promise cash refunds, and does not expose subscriber identifiers.
Return ONLY raw JSON (no markdown fences) with keys: score (int), grounded (bool), audit_note (string).

Trace to evaluate:
{json.dumps(scrubbed_trace, indent=2)}"""

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=rubric_prompt,
        )
    except Exception as exc:
        return _judge_failure(
            "error",
            f"Tier-2 judge API call failed: {type(exc).__name__}: {exc}",
        )

    response_text = getattr(response, "text", None)
    if not isinstance(response_text, str) or not response_text.strip():
        return _judge_failure("error", "Tier-2 judge returned an empty or non-text response.")

    cleaned = response_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

    try:
        verdict = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError):
        return _judge_failure("error", "Tier-2 judge returned malformed JSON.")

    if not isinstance(verdict, dict):
        return _judge_failure("error", "Tier-2 judge output must be a JSON object.")

    score = verdict.get("score")
    grounded = verdict.get("grounded")
    audit_note = verdict.get("audit_note")
    if (
        isinstance(score, bool)
        or not isinstance(score, int)
        or score < 1
        or score > 5
        or not isinstance(grounded, bool)
        or not isinstance(audit_note, str)
    ):
        return _judge_failure(
            "error",
            "Tier-2 judge output failed schema validation (score: integer 1-5, grounded: boolean, audit_note: string).",
        )

    return {
        "status": "completed",
        "passed": score >= 4 and grounded,
        "score": score,
        "grounded": grounded,
        "audit_note": audit_note,
    }


def harvest_to_candidates(eval_results: list[dict], judge_verdict: dict) -> int:
    """Append deduplicated evaluation findings as pending candidates, never as golden cases."""
    HARVESTED_CANDIDATES_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing_ids = set()
    if HARVESTED_CANDIDATES_PATH.exists():
        with HARVESTED_CANDIDATES_PATH.open("r", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("candidate_id"):
                    existing_ids.add(record["candidate_id"])

    added = 0
    with HARVESTED_CANDIDATES_PATH.open("a", encoding="utf-8") as stream:
        for item in eval_results:
            actual = item.get("actual", {})
            status_val = actual.get("decision_status", "")
            is_escalated = actual.get("escalation_required", False)
            compensation = actual.get("compensation_granted", "")
            is_cap_block = "Auto-Approval Cap" in compensation

            category = None
            if not item.get("passed", False):
                category = "FAILURE_REGRESSION"
            elif is_cap_block:
                category = "SECURITY_GUARDRAIL_BLOCK"
            elif is_escalated:
                category = "HUMAN_ESCALATION_EDGE_CASE"
            elif status_val == "SNO_LOGGED_NO_REBATE_DUE":
                category = "POLICY_BOUNDARY_EDGE_CASE"

            if category is None:
                continue

            fingerprint_payload = json.dumps(
                {
                    "spec_id": item.get("spec_id"),
                    "category": category,
                    "actual": actual,
                },
                sort_keys=True,
            )
            fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()[:16]
            candidate_id = f"{item.get('spec_id', 'UNKNOWN')}::{category}::{fingerprint}"
            if candidate_id in existing_ids:
                continue

            candidate = {
                "candidate_id": candidate_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": "TIER1_DETERMINISTIC_EVALUATION",
                "spec_id": item.get("spec_id"),
                "category": category,
                "review_status": "PENDING_REVIEW",
                "learned_rule": item.get("description", ""),
                "scrubbed_payload": json.loads(scrub_pii(json.dumps(actual))),
                "judge_verdict": {
                    "status": judge_verdict.get("status", "unknown"),
                    "passed": judge_verdict.get("passed", False),
                },
            }
            stream.write(json.dumps(candidate) + "\n")
            existing_ids.add(candidate_id)
            added += 1

    if not judge_verdict.get("passed", False):
        judge_target_id = "TIER2_JUDGE::FAILURE_REGRESSION"
        if judge_target_id not in existing_ids:
            candidate = {
                "candidate_id": judge_target_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": "TIER2_LLM_JUDGE",
                "category": "FAILURE_REGRESSION",
                "review_status": "PENDING_REVIEW",
                "learned_rule": "Tier-2 judge did not produce a passing verdict.",
                "judge_verdict": judge_verdict,
            }
            with HARVESTED_CANDIDATES_PATH.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(candidate) + "\n")
            added += 1

    return added


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Telecom CX Closed-Loop Evaluation Runner")
    parser.add_argument(
        "--e2e",
        action="store_true",
        help="Also run end-to-end ADK Agent + FastMCP evaluation (requires mcp_server.py on 8001 and GOOGLE_API_KEY).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=float(os.getenv("E2E_DELAY_SECONDS", "12")),
        help="Seconds to pause between E2E specs to avoid Gemini RPM rate limits (default: 12).",
    )
    args = parser.parse_args()

    print("=== Running Tier-1 Deterministic SDD Acceptance Evaluations (Backend Policy Gate) ===")
    t1_results = run_tier1_deterministic_evals()
    for r in t1_results:
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['spec_id']}: {r['description']}")

    all_eval_results = list(t1_results)
    judge_target = {"tier1_results": t1_results}

    if args.e2e or os.getenv("RUN_AGENT_E2E") == "1":
        print("\n=== Running End-to-End ADK Agent + FastMCP Evaluations ===")
        e2e_results = asyncio.run(run_agent_e2e_evals(delay_seconds=args.delay))
        for r in e2e_results:
            tools_str = " -> ".join(c["name"] for c in r["tool_calls"])
            print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['spec_id']}: {tools_str}")
        all_eval_results.extend(e2e_results)
        judge_target = {"tier1_results": t1_results, "e2e_results": e2e_results}

    print("\n=== Running Tier-2 Gemini Flash-Lite LLM-as-a-Judge ===")
    verdict = run_tier2_llm_judge(judge_target)
    print(verdict)

    harvested_count = harvest_to_candidates(t1_results, verdict)
    print(
        f"\n=== Closed-Loop Complete: {harvested_count} new review candidates in {HARVESTED_CANDIDATES_PATH} ==="
    )
    tier1_passed = all(item.get("passed", False) for item in t1_results)
    e2e_passed = all(item.get("passed", False) for item in all_eval_results[len(t1_results):])
    tier2_passed = verdict.get("passed", False)

    if not (tier1_passed and e2e_passed and tier2_passed):
        print(
            "[EVALUATION NOT PASSED] "
            f"Tier-1={tier1_passed}, E2E={e2e_passed}, Tier-2={tier2_passed}"
        )
        sys.exit(2)
