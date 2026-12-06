from urllib.parse import urlsplit
import re

from auth.providers.cookie import cookie_header
from auth.providers.bearer import bearer_header
from auth.providers.custom_headers import resolve_header_values


SENSITIVE_HEADER_NAMES = {
    "authorization", "cookie", "set-cookie", "x-api-key"
}


def _same_origin(left, right):
    a, b = urlsplit(left), urlsplit(right)

    def port(parts):
        return parts.port or (443 if parts.scheme == "https" else 80)

    return (
        a.scheme.lower() == b.scheme.lower()
        and (a.hostname or "").lower() == (b.hostname or "").lower()
        and port(a) == port(b)
    )


class AuthenticationManager:
    """Build per-account HTTP headers from an isolated browser session."""

    def __init__(self, auth_config=None):
        self.auth_config = auth_config or {}

    def build_headers(self, account_name, target_url, cookies,
                      captured_headers=None):
        account_config = (
            self.auth_config.get("accounts", {}).get(account_name, {}) or {}
        )
        defaults = self.auth_config.get("defaults", {}) or {}
        config = {**defaults, **account_config}
        headers = {}

        cookie_mode = config.get("cookie", "auto")
        if cookie_mode is not False:
            value = cookie_header(cookies, target_url)
            if value:
                headers["Cookie"] = value

        bearer_env = config.get("bearer_token_env")
        token = None
        if bearer_env:
            import os
            token = os.environ.get(bearer_env)
            if token is None:
                raise ValueError(
                    f"Environment variable '{bearer_env}' is not set."
                )
        elif config.get("capture_authorization", True):
            captured_headers = captured_headers or {}
            host = (urlsplit(target_url).hostname or "").lower()
            by_host = captured_headers.get("authorization_by_host", {})
            token = by_host.get(host) or captured_headers.get("authorization")

        authorization = None
        if token:
            token = str(token).strip()
            # Preserve an existing authorization scheme such as "Token" or
            # "Bearer"; otherwise use the conventional Bearer scheme.
            if re.match(r"^[A-Za-z][A-Za-z0-9_-]*\s+\S+", token):
                authorization = token
            else:
                authorization = bearer_header(token)
        if authorization:
            headers["Authorization"] = authorization

        headers.update(resolve_header_values(config.get("custom_headers", {})))
        return headers


def capture_authorization_header(request, target_url=None, allowed_hosts=None):
    """Capture Authorization only from the target or an explicitly allowed host."""
    try:
        parts = urlsplit(request.url)
        hostname = (parts.hostname or "").lower()
        allowed = {str(host).lower() for host in (allowed_hosts or [])}
        target_host = (urlsplit(target_url).hostname or "").lower() if target_url else ""
        if hostname == target_host:
            if target_url and not _same_origin(request.url, target_url):
                return None
        elif hostname not in allowed:
            return None
        return request.headers.get("authorization")
    except (AttributeError, TypeError, ValueError):
        return None
