from web_app import (
    COOKIE_NAME,
    _extract_visitor_id,
    _visitor_cookie_value,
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
