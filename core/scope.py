"""Centralized URL scope validation."""

from dataclasses import dataclass
from urllib.parse import urlsplit


def _origin(url):
    """Return (scheme, host, port) for an http(s) URL, otherwise None."""
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"} or not parts.hostname:
            return None
        return scheme, parts.hostname.lower(), parts.port or (443 if scheme == "https" else 80)
    except (AttributeError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Scope:
    """Allow configured hostnames; optional host:port entries constrain ports."""

    allowed_hosts: frozenset[str]
    target_url: str | None = None

    @classmethod
    def from_config(cls, config):
        hosts = (str(host).strip().lower() for host in config.get("allowed_hosts") or [])
        return cls(frozenset(host for host in hosts if host), config.get("target_url"))

    def contains(self, url):
        origin = _origin(url)
        if origin is None:
            return False
        parts = urlsplit(url)
        if parts.username is not None or parts.password is not None:
            return False
        _, host, port = origin
        return host in self.allowed_hosts or f"{host}:{port}" in self.allowed_hosts

    def validate_target(self):
        if not self.target_url:
            raise ValueError("The target_url field is missing.")
        if not self.contains(self.target_url):
            raise ValueError("Target URL is outside the configured scope.")

    def validate_request(self, url):
        """Return (allowed, reason). Requests to the target host must use the target origin."""
        if not self.contains(url):
            return False, "Request URL is outside the allowed scope."
        target = _origin(self.target_url) if self.target_url else None
        if target is None:
            return True, None
        scheme, host, port = _origin(url)
        if host == target[1]:
            if (scheme, host, port) != target:
                return False, "Request URL does not match the target origin's scheme and port."
        elif f"{host}:{port}" not in self.allowed_hosts and port != (
            443 if scheme == "https" else 80
        ):
            return False, "Non-default port is not explicitly allowed for this API host."
        return True, None

    def allows(self, url):
        return self.validate_request(url)[0]
