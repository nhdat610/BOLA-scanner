from core.redaction import clean_headers, clean_url, redact_data, sanitize_response_body


def test_redacts_sensitive_headers_and_nested_data():
    result = clean_headers(
        {"X-API-Key": "secret", "X-Auth-Token": "token", "Content-Type": "application/json"}
    )
    assert result["X-API-Key"] == "[REDACTED]"
    assert result["X-Auth-Token"] == "[REDACTED]"
    assert result["Content-Type"] == "application/json"
    assert redact_data({"user": {"email": "a@b.test", "id": 7}})["user"]["id"] == 7


def test_redacts_sensitive_query_parameters():
    assert "token=%5BREDACTED%5D" in clean_url("https://example.test/a?token=abc&id=3")


def test_sanitize_json_response():
    body = sanitize_response_body('{"id": 1, "token": "secret"}', "application/json")
    assert body == {"id": 1, "token": "[REDACTED]"}


def test_ignore_non_json_response():
    assert sanitize_response_body("<html>Example</html>", "text/html") is None
    assert sanitize_response_body(None, "application/json") is None


def test_redact_nested_sensitive_data():
    result = redact_data({"id": 1, "user": {"email": "test@example.com", "name": "Test User"}})
    assert result["id"] == 1
    assert result["user"]["email"] == "[REDACTED]"
    assert result["user"]["name"] == "Test User"
