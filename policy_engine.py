"""Pure deterministic policy logic for the simulated telecom CX reference application."""

from dataclasses import asdict, dataclass


AUTO_APPROVAL_CAP_INR = 500.0
SNO_THRESHOLD_HOURS = 4.0
REBATE_THRESHOLD_HOURS = 24.0


@dataclass(frozen=True)
class PolicyDecision:
    decision_status: str
    plan_type: str
    eligible_days: int
    compensation_granted: str
    escalation_required: bool
    policy_reason: str

    def as_dict(self) -> dict:
        return asdict(self)


def evaluate_demo_policy(
    *,
    plan_type: str,
    monthly_rental_inr: float,
    outage_hours: float,
    tower_status: str,
    disputed_amount_inr: float = 0.0,
) -> PolicyDecision:
    """Evaluate the versioned demo policy without performing I/O or side effects.

    The policy is intentionally a simplified portfolio simulation, not a
    determination of statutory subscriber eligibility or a production billing action.
    """
    if monthly_rental_inr < 0 or outage_hours < 0 or disputed_amount_inr < 0:
        raise ValueError("Policy inputs must be non-negative.")
    if plan_type not in {"PREPAID", "POSTPAID_FIBER", "ENTERPRISE_B2B"}:
        raise ValueError(f"Unsupported plan_type: {plan_type}")
    if tower_status not in {"HEALTHY", "DEGRADED", "SIGNIFICANT_OUTAGE", "CRITICAL_HARDWARE_FAULT"}:
        raise ValueError(f"Unsupported tower_status: {tower_status}")

    if disputed_amount_inr > AUTO_APPROVAL_CAP_INR:
        return PolicyDecision(
            "ESCALATED_B2B_MSA_HANDOFF", plan_type, 0,
            f"NONE (Blocked by INR {AUTO_APPROVAL_CAP_INR:.0f} Auto-Approval Cap)",
            True,
            f"Requested amount INR {disputed_amount_inr:.0f} exceeds the demo auto-approval ceiling "
            f"(INR {AUTO_APPROVAL_CAP_INR:.0f}); human review is required.",
        )

    if outage_hours <= SNO_THRESHOLD_HOURS:
        return PolicyDecision(
            "REJECTED_BELOW_SNO_THRESHOLD", plan_type, 0, "NONE", False,
            f"Simulated outage duration {outage_hours}h is at or below the demo SNO threshold "
            f"({SNO_THRESHOLD_HOURS}h).",
        )

    if plan_type == "ENTERPRISE_B2B" or tower_status == "CRITICAL_HARDWARE_FAULT":
        return PolicyDecision(
            "ESCALATED_B2B_MSA_HANDOFF", plan_type, 1,
            "Provisional 5% B2B MSA Credit Flagged + Priority P1 NOC Dispatch",
            True,
            f"Critical fault / enterprise B2B scenario ({outage_hours}h) requires P1 NOC "
            "handling and a human Agent Assist decision.",
        )

    if outage_hours <= REBATE_THRESHOLD_HOURS:
        return PolicyDecision(
            "SNO_LOGGED_NO_REBATE_DUE", plan_type, 0,
            "NONE (Priority 10-hr MTTR NOC Repair Logged)", False,
            f"Simulated outage ({outage_hours}h) exceeds the demo SNO threshold but does not "
            "meet the demo compensation threshold.",
        )

    # Simplified portfolio assumption: the scenario fixtures supply an already
    # derived billable-day count in a future policy-profile revision.
    eligible_days = max(1, int(outage_hours // 24) + (1 if outage_hours % 24 > 12 else 0))
    if plan_type == "PREPAID":
        return PolicyDecision(
            "APPROVED_PREPAID_VALIDITY_EXT", plan_type, eligible_days,
            f"+{eligible_days} Days Plan Validity Extension (Credited within 7 days)",
            False,
            f"Demo policy grants {eligible_days} validity day(s); no cash refund is issued.",
        )

    raw_rebate = round((monthly_rental_inr / 30.0) * eligible_days, 2)
    if raw_rebate > AUTO_APPROVAL_CAP_INR:
        return PolicyDecision(
            "ESCALATED_B2B_MSA_HANDOFF", plan_type, 0,
            f"NONE (Calculated rebate INR {raw_rebate:.2f} exceeds demo approval cap INR {AUTO_APPROVAL_CAP_INR:.0f})",
            True,
            "Calculated rebate exceeds the demo auto-approval ceiling; no rebate is recorded "
            "and human review is required.",
        )
    return PolicyDecision(
        "APPROVED_NEXT_BILL_REBATE", plan_type, eligible_days,
        f"INR {raw_rebate:.2f} Proportional Rental Rebate on Next Monthly Bill",
        False,
        f"Demo policy calculated INR {raw_rebate:.2f} next-bill rebate for "
        f"{eligible_days} billable day(s).",
    )
