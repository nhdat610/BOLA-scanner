import asyncio

import executor.runner as runner
from executor.runner import validate_test_case


CONFIG = {
    "target_url": "http://localhost:8888/",
    "allowed_hosts": ["localhost"],
    "execution": {
        "enabled": True,
        "allow_mutation": False,
        "allowed_methods": ["GET", "HEAD", "OPTIONS"],
    },
}


def make_test_case(method="GET", url="http://localhost:8888/api/v1/users/1", body=None):
    return {
        "id": "TC001",
        "source_account": "test_user_a",
        "object_owner_account": "test_user_b",
        "method": method,
        "request": {"method": method, "url": url, "body": body},
    }


def test_allow_safe_method():
    valid, reason = validate_test_case(make_test_case("GET"), CONFIG)

    assert valid
    assert reason is None


def test_reject_unsafe_method():
    valid, reason = validate_test_case(make_test_case("DELETE"), CONFIG)

    assert not valid
    assert "not allowed" in reason


def test_reject_request_outside_scope():
    valid, reason = validate_test_case(make_test_case(url="http://example.com/api/users"), CONFIG)

    assert not valid
    assert "outside the allowed scope" in reason


def test_reject_different_origin():
    valid, reason = validate_test_case(
        make_test_case(url="http://localhost:8025/api/users"), CONFIG
    )

    assert not valid
    assert "scheme and port" in reason


def test_reject_request_body_for_get():
    valid, reason = validate_test_case(make_test_case("GET", body={"id": 2}), CONFIG)

    assert not valid
    assert "Request body" in reason


def test_execution_disabled():
    config = {**CONFIG, "execution": {**CONFIG["execution"], "enabled": False}}

    valid, reason = validate_test_case(make_test_case(), config)

    assert not valid
    assert "disabled" in reason


def test_allow_different_explicit_api_host():
    config = {
        **CONFIG,
        "allowed_hosts": ["localhost", "api.example.test"],
    }
    valid, reason = validate_test_case(
        make_test_case(url="https://api.example.test/api/users/2"),
        config,
    )
    assert valid
    assert reason is None


def _cases(count):
    return [
        {
            "id": f"TC{index + 1}",
            "source_account": "a",
            "object_owner_account": "b",
            "method": "GET",
            "endpoint": "/items/{id}",
            "location": "path",
            "request": {"method": "GET", "url": "http://localhost:8888/items/1", "body": None},
        }
        for index in range(count)
    ]


def _run(monkeypatch, cases, execution, sessions):
    sent = []

    async def fake_send(client, method, request, headers, timeout_s, max_body):
        sent.append((method, request["url"], "Authorization" in headers or "Cookie" in headers))
        return {"status": 200, "body": {"id": 1}, "error": None}, 1.0

    monkeypatch.setattr(runner, "_send", fake_send)
    config = {
        "target_url": "http://localhost:8888/",
        "allowed_hosts": ["localhost"],
        "auth": {"accounts": {"a": {}, "b": {}}},
        "execution": {"delay_ms": 0, **execution},
    }
    return asyncio.run(runner.execute_test_cases(cases, config, sessions)), sent


def test_request_budget_includes_control_requests(monkeypatch):
    sessions = {"a": {}, "b": {"cookies": [{"name": "s", "value": "1", "domain": "localhost"}]}}
    results, sent = _run(monkeypatch, _cases(3), {"max_requests": 3}, sessions)
    assert len(sent) == 3  # test + owner control + anonymous control
    assert results[0]["executed"] and results[0]["controls_run"]
    assert results[0]["owner_response"]["status"] == 200
    assert results[0]["anonymous_response"]["status"] == 200
    assert all(
        item["status"] == "skipped" and "max_requests" in item["reason"] for item in results[1:]
    )


def test_anonymous_control_is_sent_without_credentials(monkeypatch):
    sessions = {"a": {"cookies": [{"name": "s", "value": "1", "domain": "localhost"}]}, "b": {}}
    _, sent = _run(monkeypatch, _cases(1), {}, sessions)
    assert [with_credentials for _, _, with_credentials in sent] == [True, False, False]


def test_controls_are_shared_between_cases_with_the_same_url(monkeypatch):
    results, sent = _run(monkeypatch, _cases(2), {}, {"a": {}, "b": {}})
    assert len(sent) == 2 + 2  # two tests, one shared owner control, one shared anonymous control
    assert all(item["controls_run"] for item in results)


def test_controls_disabled_and_mutation_blocked(monkeypatch):
    cases = _cases(1) + [
        {
            **_cases(1)[0],
            "id": "TC2",
            "method": "POST",
            "request": {"method": "POST", "url": "http://localhost:8888/items", "body": {}},
        }
    ]
    results, sent = _run(monkeypatch, cases, {"controls": False}, {"a": {}, "b": {}})
    assert len(sent) == 1
    assert "controls_run" not in results[0]
    assert results[1]["status"] == "skipped"
