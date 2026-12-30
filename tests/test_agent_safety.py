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
