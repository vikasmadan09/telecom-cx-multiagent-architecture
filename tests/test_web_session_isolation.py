import json

from web_app import (
    COOKIE_NAME,
    _extract_visitor_id,
    _visitor_cookie_value,
    _rewrite_user_path,
    _rewrite_run_body,
)


def test_new_visitor_id_uses_128_bits_of_randomness():
    visitor_id, is_new = _extract_visitor_id([])

    assert is_new is True
    assert len(visitor_id) == 32
    assert all(char in "0123456789abcdef" for char in visitor_id)


def test_existing_valid_visitor_cookie_is_reused():
    visitor_id, is_new = _extract_visitor_id(
        [(b"cookie", f"{COOKIE_NAME}=0123456789abcdef0123456789abcdef".encode())]
    )

    assert visitor_id == "0123456789abcdef0123456789abcdef"
    assert is_new is False


def test_legacy_short_visitor_cookie_is_not_accepted():
    visitor_id, is_new = _extract_visitor_id(
        [(b"cookie", f"{COOKIE_NAME}=0123456789ab".encode())]
    )

    assert is_new is True
    assert len(visitor_id) == 32


def test_session_cookie_is_httponly_and_samesite_lax():
    value = _visitor_cookie_value("a" * 32)

    assert "HttpOnly" in value
    assert "SameSite=Lax" in value
    assert value.startswith(f"{COOKIE_NAME}=")


def test_user_scoped_adk_routes_are_bound_to_cookie_identity():
    visitor_id = "a" * 32

    assert _rewrite_user_path(
        "/apps/telecom_agent/users/attacker/sessions/session-1", visitor_id
    ) == f"/apps/telecom_agent/users/{visitor_id}/sessions/session-1"
    assert _rewrite_user_path("/users/attacker", visitor_id) == f"/users/{visitor_id}"


def test_non_user_path_is_unchanged():
    visitor_id = "a" * 32

    assert _rewrite_user_path("/run_sse", visitor_id) == "/run_sse"


def test_run_body_forces_cookie_identity_when_user_id_is_spoofed():
    visitor_id = "a" * 32
    body = b'{"app_name":"telecom_agent","user_id":"attacker","session_id":"s1"}'

    rewritten = json.loads(_rewrite_run_body(body, visitor_id))

    assert rewritten["user_id"] == visitor_id


def test_run_body_sets_cookie_identity_when_user_id_is_missing():
    visitor_id = "b" * 32
    body = b'{"app_name":"telecom_agent","session_id":"s1"}'

    rewritten = json.loads(_rewrite_run_body(body, visitor_id))

    assert rewritten["user_id"] == visitor_id


def test_run_body_rewrites_legacy_user_id_alias():
    visitor_id = "c" * 32
    body = b'{"userId":"attacker","session_id":"s1"}'

    rewritten = json.loads(_rewrite_run_body(body, visitor_id))

    assert rewritten["user_id"] == visitor_id
    assert rewritten["userId"] == visitor_id
