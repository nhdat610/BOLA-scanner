"""Per-account HTTP headers built from a captured browser session.

Short-lived tokens (for example a JWT that expires after a few minutes) can be renewed
without a browser: an account may define a ``login`` request in the configuration, and
``refresh_session`` replaces the captured token with a fresh one.
"""

import logging
import os
import re
import time
from urllib.parse import urlsplit

import httpx

from core.scope import Scope

logger = logging.getLogger(__name__)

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


# ---------------------------------------------------------------------------
# Token renewal
# ---------------------------------------------------------------------------

DEFAULT_LOGIN_MIN_INTERVAL_S = 30


def login_settings(auth_config, account_name):
    """Return the account's ``login`` configuration, or None when it has none."""
    auth_config = auth_config or {}
    account = (auth_config.get("accounts") or {}).get(account_name) or {}
    settings = {**(auth_config.get("defaults") or {}), **account}.get("login")
    return settings if isinstance(settings, dict) and settings.get("url") else None


def validate_login_settings(account_name, settings):
    """Raise ValueError when a ``login`` block is malformed (used by config validation)."""
    if not isinstance(settings, dict):
        raise ValueError(f"auth.accounts.{account_name}.login must be an object.")
    if not isinstance(settings.get("url"), str) or not settings["url"].strip():
        raise ValueError(f"auth.accounts.{account_name}.login.url must be a non-empty string.")
    method = settings.get("method", "POST")
    if not isinstance(method, str) or method.upper() not in {"POST", "PUT", "GET"}:
        raise ValueError(f"auth.accounts.{account_name}.login.method must be POST, PUT or GET.")
    if "body" in settings and not isinstance(settings["body"], (dict, type(None))):
        raise ValueError(f"auth.accounts.{account_name}.login.body must be an object.")
    for key in ("token_path", "scheme"):
        if key in settings and not isinstance(settings[key], str):
            raise ValueError(f"auth.accounts.{account_name}.login.{key} must be a string.")
    hosts = settings.get("hosts")
    if hosts is not None and not (
        isinstance(hosts, list) and all(isinstance(host, str) and host for host in hosts)
    ):
        raise ValueError(f"auth.accounts.{account_name}.login.hosts must be a list of hostnames.")
    interval = settings.get("min_interval_s", DEFAULT_LOGIN_MIN_INTERVAL_S)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or interval < 0:
        raise ValueError(f"auth.accounts.{account_name}.login.min_interval_s must be >= 0.")


def _resolve_env(value):
    """Replace whole-string ``${NAME}`` references (also inside objects and lists)."""
    if isinstance(value, str):
        match = _ENV_REFERENCE.match(value)
        return _env(match.group(1)) if match else value
    if isinstance(value, dict):
        return {key: _resolve_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_env(item) for item in value]
    return value


def _value_at(data, path):
    """Read a dotted path (``data.token``) from parsed JSON."""
    current = data
    for part in str(path).split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def can_login(auth_config, account_name):
    return login_settings(auth_config, account_name) is not None


def login_is_due(auth_config, account_name, session, now=None):
    """False while the previous login is younger than ``min_interval_s``.

    This bounds the number of login requests when the application answers 401 for
    reasons other than an expired token.
    """
    settings = login_settings(auth_config, account_name)
    if not settings:
        return False
    last = (session or {}).get("login_at")
    if last is None:
        return True
    interval = settings.get("min_interval_s", DEFAULT_LOGIN_MIN_INTERVAL_S)
    return (time.monotonic() if now is None else now) - last >= interval


async def refresh_session(client, config, account_name, session, timeout_s=10):
    """Log in again as ``account_name`` and store the new token in ``session``.

    Returns True on success. Credentials come only from environment variables and are
    never logged. Any failure is reported without the response body.
    """
    auth_config = config.get("auth") or {}
    settings = login_settings(auth_config, account_name)
    if not settings:
        return False

    url = settings["url"]
    allowed, reason = Scope.from_config(config).validate_request(url)
    if not allowed:
        logger.warning("Login for %s skipped: %s", account_name, reason)
        return False

    try:
        response = await client.request(
            str(settings.get("method", "POST")).upper(),
            url,
            json=_resolve_env(settings.get("body")),
            headers={"Accept": "application/json"},
            timeout=timeout_s,
            follow_redirects=False,
        )
        token = _value_at(response.json(), settings.get("token_path", "access_token"))
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Login for %s failed: %s: %s", account_name, type(error).__name__, error)
        return False

    if not 200 <= response.status_code < 300 or not isinstance(token, str) or not token.strip():
        logger.warning("Login for %s failed: HTTP %s", account_name, response.status_code)
        return False

    scheme = settings.get("scheme", "Bearer")
    header = f"{scheme} {token.strip()}".strip()
    hosts = settings.get("hosts") or [urlsplit(url).hostname]
    captured = session.setdefault("captured_headers", {})
    by_host = captured.setdefault("authorization_by_host", {})
    for host in hosts:
        by_host[str(host).lower()] = header
    session["login_at"] = time.monotonic()
    logger.info("Renewed the session token of %s", account_name)
    return True


async def refresh_sessions(config, sessions, client=None):
    """Renew the token of every account that defines a ``login`` request."""
    auth_config = config.get("auth") or {}
    accounts = [name for name in sessions if can_login(auth_config, name)]
    if not accounts:
        return {}
    owns_client = client is None
    client = client or httpx.AsyncClient(follow_redirects=False)
    try:
        return {
            name: await refresh_session(client, config, name, sessions[name]) for name in accounts
        }
    finally:
        if owns_client:
            await client.aclose()
