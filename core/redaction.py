"""Redaction of credentials and personal data in captured and generated HTTP data."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED = "[REDACTED]"

_EXACT = {
    "authorization",
    "cookie",
    "setcookie",
    "token",
    "password",
    "passwd",
    "secret",
    "apikey",
    "session",
    "sessionid",
    "email",
    "phone",
    "number",
    "phonenumber",
    "fullname",
    "firstname",
    "lastname",
    "accesstoken",
    "refreshtoken",
    "idtoken",
    "jwt",
    "csrf",
    "xsrf",
    "xapikey",
    "xauthtoken",
    "xcsrftoken",
}
_WORDS = {
    "password",
    "passwd",
    "secret",
    "token",
    "email",
    "phone",
    "jwt",
    "authorization",
    "cookie",
}


def is_sensitive_key(key):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)).lower().replace("-", "_")
    compact = text.replace("_", "")
    parts = [part for part in text.split("_") if part]
    return compact in _EXACT or any(part in _WORDS for part in parts)


def redact_data(data):
    if isinstance(data, dict):
        return {
            key: REDACTED if is_sensitive_key(key) else redact_data(value)
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [redact_data(value) for value in data]
    return data


def clean_headers(headers):
    return {
        key: REDACTED if is_sensitive_key(key) else value for key, value in (headers or {}).items()
    }


def clean_url(url):
    parts = urlsplit(url)
    query = [
        (key, REDACTED if is_sensitive_key(key) else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def sanitize_response_body(raw, content_type):
    if not raw or "json" not in (content_type or "").lower():
        return None
    try:
        return redact_data(json.loads(raw))
    except (ValueError, TypeError):
        return None
