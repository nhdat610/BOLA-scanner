import pytest

from auth.auth_manager import build_headers

AUTH = {"accounts": {"a": {}}}


def test_cookie_header_is_built_for_account_session():
    headers = build_headers(
        AUTH,
        "a",
        "http://localhost:8888/",
        [{"name": "JSESSIONID", "value": "abc", "domain": "localhost"}],
        {},
    )
    assert headers["Cookie"] == "JSESSIONID=abc"


def test_captured_bearer_is_reused():
    headers = build_headers(
        AUTH, "a", "http://localhost:8888/", [], {"authorization": "Bearer test-token"}
    )
    assert headers["Authorization"] == "Bearer test-token"


def test_captured_token_by_host_keeps_scheme_or_adds_bearer():
    captured = {"authorization_by_host": {"localhost": "Token abc"}}
    assert (
        build_headers(AUTH, "a", "http://localhost/x", [], captured)["Authorization"] == "Token abc"
    )
    captured = {"authorization_by_host": {"localhost": "abc"}}
    assert (
        build_headers(AUTH, "a", "http://localhost/x", [], captured)["Authorization"]
        == "Bearer abc"
    )


def test_custom_headers_override_captured_values():
    auth = {"accounts": {"a": {"custom_headers": {"X-Test": "yes"}}}}
    assert build_headers(auth, "a", "http://localhost:8888/", [], {})["X-Test"] == "yes"


def test_token_and_header_values_can_come_from_environment(monkeypatch):
    monkeypatch.setenv("TEST_TOKEN", "secret")
    auth = {
        "accounts": {
            "a": {"bearer_token_env": "TEST_TOKEN", "custom_headers": {"X-Key": "${TEST_TOKEN}"}}
        }
    }
    headers = build_headers(auth, "a", "http://localhost/", [], {})
    assert headers["Authorization"] == "Bearer secret"
    assert headers["X-Key"] == "secret"


def test_missing_environment_variable_is_an_error(monkeypatch):
    monkeypatch.delenv("MISSING_TOKEN", raising=False)
    auth = {"accounts": {"a": {"bearer_token_env": "MISSING_TOKEN"}}}
    with pytest.raises(ValueError, match="MISSING_TOKEN"):
        build_headers(auth, "a", "http://localhost/", [], {})
