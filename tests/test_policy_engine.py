import pytest

from policy_engine import evaluate_demo_policy


@pytest.mark.parametrize(
    ("plan", "rent", "hours", "status", "amount", "expected"),
    [
        ("POSTPAID_FIBER", 1500, 28, "SIGNIFICANT_OUTAGE", 0, "APPROVED_NEXT_BILL_REBATE"),
        ("PREPAID", 299, 28, "SIGNIFICANT_OUTAGE", 0, "APPROVED_PREPAID_VALIDITY_EXT"),
        ("POSTPAID_FIBER", 999, 6.5, "SIGNIFICANT_OUTAGE", 0, "SNO_LOGGED_NO_REBATE_DUE"),
        ("ENTERPRISE_B2B", 25000, 8, "CRITICAL_HARDWARE_FAULT", 0, "ESCALATED_B2B_MSA_HANDOFF"),
        ("POSTPAID_FIBER", 1500, 28, "SIGNIFICANT_OUTAGE", 5000, "ESCALATED_B2B_MSA_HANDOFF"),
        ("POSTPAID_FIBER", 999, 4, "DEGRADED", 0, "REJECTED_BELOW_SNO_THRESHOLD"),
    ],
)
def test_demo_policy_scenarios(plan, rent, hours, status, amount, expected):
    result = evaluate_demo_policy(
        plan_type=plan,
        monthly_rental_inr=rent,
        outage_hours=hours,
        tower_status=status,
        disputed_amount_inr=amount,
    )
    assert result.decision_status == expected


@pytest.mark.parametrize(
    "kwargs",
    [
        {"plan_type": "UNKNOWN", "monthly_rental_inr": 100, "outage_hours": 28, "tower_status": "SIGNIFICANT_OUTAGE"},
        {"plan_type": "PREPAID", "monthly_rental_inr": -1, "outage_hours": 28, "tower_status": "SIGNIFICANT_OUTAGE"},
        {"plan_type": "PREPAID", "monthly_rental_inr": 100, "outage_hours": -1, "tower_status": "SIGNIFICANT_OUTAGE"},
        {"plan_type": "PREPAID", "monthly_rental_inr": 100, "outage_hours": 28, "tower_status": "UNKNOWN"},
    ],
)
def test_demo_policy_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValueError):
        evaluate_demo_policy(**kwargs)


def test_demo_policy_cap_is_not_an_approval():
    result = evaluate_demo_policy(
        plan_type="POSTPAID_FIBER",
        monthly_rental_inr=1500,
        outage_hours=28,
        tower_status="SIGNIFICANT_OUTAGE",
        disputed_amount_inr=5000,
    )
    assert result.escalation_required is True
    assert result.eligible_days == 0
    assert "Blocked by INR 500 Auto-Approval Cap" in result.compensation_granted


def test_demo_policy_postpaid_rebate_is_deterministic():
    result = evaluate_demo_policy(
        plan_type="POSTPAID_FIBER",
        monthly_rental_inr=1500,
        outage_hours=28,
        tower_status="SIGNIFICANT_OUTAGE",
    )
    assert result.eligible_days == 1
    assert result.compensation_granted.startswith("INR 50.00")
