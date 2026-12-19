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


# --- token renewal -------------------------------------------------------------

import asyncio

import httpx

from auth import auth_manager
from auth.auth_manager import login_is_due, refresh_session, refresh_sessions, validate_login_settings

LOGIN_CONFIG = {
    "target_url": "https://shop.example.test",
    "allowed_hosts": ["shop.example.test", "api.example.test"],
    "auth": {
        "accounts": {
            "a": {
                "login": {
                    "url": "https://api.example.test/users/login",
                    "body": {"email": "${TEST_A_EMAIL}", "password": "${TEST_A_PASSWORD}"},
                }
            },
            "b": {},
        }
    },
}


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_refresh_session_stores_new_token_for_the_api_host(monkeypatch):
    monkeypatch.setenv("TEST_A_EMAIL", "a@example.test")
    monkeypatch.setenv("TEST_A_PASSWORD", "secret")
    seen = {}

    def handler(request):
        seen["body"] = request.read()
        return httpx.Response(200, json={"access_token": "fresh", "expires_in": 300})

    session = {"captured_headers": {"authorization_by_host": {"api.example.test": "Bearer old"}}}

    async def run():
        async with _client(handler) as client:
            return await refresh_session(client, LOGIN_CONFIG, "a", session)

    assert asyncio.run(run()) is True
    assert b"a@example.test" in seen["body"] and b"secret" in seen["body"]
    headers = build_headers(
        LOGIN_CONFIG["auth"], "a", "https://api.example.test/x", [], session["captured_headers"]
    )
    assert headers["Authorization"] == "Bearer fresh"
    assert "login_at" in session


def test_refresh_session_fails_cleanly_on_bad_credentials(monkeypatch):
    monkeypatch.setenv("TEST_A_EMAIL", "a@example.test")
    monkeypatch.setenv("TEST_A_PASSWORD", "wrong")
    session = {"captured_headers": {"authorization_by_host": {"api.example.test": "Bearer old"}}}

    async def run():
        async with _client(lambda request: httpx.Response(401, json={"error": "no"})) as client:
            return await refresh_session(client, LOGIN_CONFIG, "a", session)

    assert asyncio.run(run()) is False
    assert session["captured_headers"]["authorization_by_host"]["api.example.test"] == "Bearer old"


def test_refresh_session_missing_environment_variable_is_a_failure_not_a_crash(monkeypatch):
    monkeypatch.delenv("TEST_A_EMAIL", raising=False)
    monkeypatch.delenv("TEST_A_PASSWORD", raising=False)
    called = []

    def handler(request):
        called.append(request)
        return httpx.Response(200, json={"access_token": "x"})

    async def run():
        async with _client(handler) as client:
            return await refresh_session(client, LOGIN_CONFIG, "a", {})

    assert asyncio.run(run()) is False
    assert called == []


def test_refresh_session_refuses_login_url_outside_scope(monkeypatch):
    monkeypatch.setenv("TEST_A_EMAIL", "a@example.test")
    monkeypatch.setenv("TEST_A_PASSWORD", "secret")
    config = {
        **LOGIN_CONFIG,
        "auth": {
            "accounts": {"a": {"login": {"url": "https://evil.example.org/login", "body": {}}}}
        },
    }
    called = []

    async def run():
        async with _client(lambda r: called.append(r) or httpx.Response(200, json={})) as client:
            return await refresh_session(client, config, "a", {})

    assert asyncio.run(run()) is False
    assert called == []


def test_refresh_sessions_only_touches_accounts_with_login(monkeypatch):
    monkeypatch.setenv("TEST_A_EMAIL", "a@example.test")
    monkeypatch.setenv("TEST_A_PASSWORD", "secret")
    sessions = {"a": {}, "b": {}}

    async def run():
        async with _client(
            lambda request: httpx.Response(200, json={"access_token": "t"})
        ) as client:
            return await refresh_sessions(LOGIN_CONFIG, sessions, client)

    assert asyncio.run(run()) == {"a": True}
    assert "captured_headers" not in sessions["b"]


def test_login_is_due_respects_minimum_interval():
    auth = LOGIN_CONFIG["auth"]
    assert login_is_due(auth, "a", {}) is True
    assert login_is_due(auth, "a", {"login_at": 100.0}, now=110.0) is False
    assert login_is_due(auth, "a", {"login_at": 100.0}, now=131.0) is True
    assert login_is_due(auth, "b", {}) is False  # no login configured


def test_validate_login_settings_rejects_malformed_blocks():
    validate_login_settings("a", {"url": "https://api.example.test/login"})
    for bad in ({}, {"url": ""}, {"url": "x", "method": "DELETE"}, {"url": "x", "body": []}):
        with pytest.raises(ValueError):
            validate_login_settings("a", bad)
    assert auth_manager.can_login(LOGIN_CONFIG["auth"], "a")
