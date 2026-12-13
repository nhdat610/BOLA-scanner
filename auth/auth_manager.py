"""Per-account HTTP headers built from a captured browser session."""

import os
import re
from urllib.parse import urlsplit

_ENV_REFERENCE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_HAS_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*\s+\S+")


def _env(name):
    value = os.environ.get(name)
    if value is None:
        raise ValueError(f"Environment variable '{name}' is not set.")
    return value


def _cookie_header(cookies, url):
    host = (urlsplit(url).hostname or "").lower()
    pairs = []
    for cookie in cookies:
        domain = cookie.get("domain", "").lstrip(".").lower()
        if domain and (host == domain or host.endswith("." + domain)):
            pairs.append(f"{cookie['name']}={cookie['value']}")
    return "; ".join(pairs)


def _authorization(config, url, captured_headers):
    if config.get("bearer_token_env"):
        token = _env(config["bearer_token_env"])
    elif config.get("capture_authorization", True):
        host = (urlsplit(url).hostname or "").lower()
        by_host = captured_headers.get("authorization_by_host", {})
        token = by_host.get(host) or captured_headers.get("authorization")
    else:
        token = None
    if not token:
        return None
    token = str(token).strip()
    # Keep an existing scheme such as "Token" or "Bearer"; otherwise assume Bearer.
    return token if _HAS_SCHEME.match(token) else f"Bearer {token}"


def _custom_headers(headers):
    result = {}
    for name, value in (headers or {}).items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise ValueError("Custom header names and values must be strings.")
        match = _ENV_REFERENCE.match(value)
        result[name] = _env(match.group(1)) if match else value
    return result


def build_headers(auth_config, account_name, url, cookies, captured_headers=None):
    """Build request headers for one account and one request URL."""
    auth_config = auth_config or {}
    account = (auth_config.get("accounts") or {}).get(account_name) or {}
    config = {**(auth_config.get("defaults") or {}), **account}
    headers = {}
    if config.get("cookie", "auto") is not False:
        cookie = _cookie_header(cookies, url)
        if cookie:
            headers["Cookie"] = cookie
    authorization = _authorization(config, url, captured_headers or {})
    if authorization:
        headers["Authorization"] = authorization
    headers.update(_custom_headers(config.get("custom_headers")))
    return headers
