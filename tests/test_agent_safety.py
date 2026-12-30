from types import SimpleNamespace

from telecom_agent.agent import mask_pii_in_response


def response_with_text(*texts):
    return SimpleNamespace(
        content=SimpleNamespace(
            parts=[SimpleNamespace(text=text) for text in texts]
        )
    )


def test_masks_subscriber_identifiers_in_generated_text():
    response = response_with_text(
        "Subscriber SUB-POST-101 is affected; contact number 9876543210."
    )

    result = mask_pii_in_response(None, response)

    assert result is response
    assert response.content.parts[0].text == (
        "Subscriber SUB-***-101 is affected; contact number XXXXXX3210."
    )


def test_masks_multiple_identifiers_across_response_parts():
    response = response_with_text(
        "Primary subscriber: SUB-ENT-404",
        "Alternate contact: 9123456780",
    )

    result = mask_pii_in_response(None, response)

    assert result is response
    assert response.content.parts[0].text == "Primary subscriber: SUB-***-404"
    assert response.content.parts[1].text == "Alternate contact: XXXXXX6780"


def test_does_not_mutate_or_return_unchanged_response():
    response = response_with_text("No personal identifiers are present.")

    result = mask_pii_in_response(None, response)

    assert result is None
    assert response.content.parts[0].text == "No personal identifiers are present."


def test_empty_or_non_text_response_is_ignored():
    empty = SimpleNamespace(content=None)
    non_text = SimpleNamespace(
        content=SimpleNamespace(parts=[SimpleNamespace(text=None)])
    )

    assert mask_pii_in_response(None, empty) is None
    assert mask_pii_in_response(None, non_text) is None


def test_static_demo_welcome_text_is_left_unchanged():
    guide = "Welcome to the **Telecom 5G Anomaly demo**. Example: SUB-POST-101."
    response = response_with_text(guide)

    result = mask_pii_in_response(None, response)

    assert result is None
    assert response.content.parts[0].text == guide


def test_supervisor_enforces_evidence_gated_downstream_routing():
    from telecom_agent.agent import root_agent

    instruction = root_agent.instruction

    assert "If OSS returns `tool_status: ERROR`" in instruction
    assert "do not invoke BSS or NOC" in instruction
    assert "A failed BSS decision alone is not an escalation trigger" in instruction
    assert "verified tower_id from OSS" in instruction


def test_domain_agents_have_disjoint_least_privilege_toolsets():
    from telecom_agent.agent import (
        billing_sla_agent,
        network_telemetry_agent,
        noc_escalation_agent,
    )

    assert [tool.name for tool in network_telemetry_agent.tools] == ["diagnose_tower_anomaly"]
    assert [tool.name for tool in billing_sla_agent.tools] == ["evaluate_sla_rebate"]
    assert [tool.name for tool in noc_escalation_agent.tools] == ["create_noc_escalation_ticket"]
