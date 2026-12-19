"""Configuration defaults, loading and validation."""

import copy
import json
import re
from pathlib import Path

from auth.auth_manager import validate_login_settings

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

DEFAULTS = {
    "crawl": {
        "max_pages": 30,
        "max_depth": 2,
        "timeout_ms": 10000,
        "network_wait_timeout_ms": 2000,
        "network_quiet_ms": 500,
        "network_quiet_timeout_ms": 5000,
        "max_response_body": 10000000,
        "headless": False,
        "exclude_patterns": [r"/(?:logout|signout)(?:/|$)"],
    },
    "openapi": {"url": None, "file": None, "auto_discover": True},
    "generation": {"max_per_group": 6},
    "execution": {
        "enabled": True,
        "allow_mutation": False,
        "allowed_methods": sorted(SAFE_METHODS),
        "max_requests": 100,
        "delay_ms": 500,
        "timeout_ms": 10000,
        "max_response_body": 10000000,
        "controls": True,
    },
    "analysis": {"same_data_threshold": 0.8, "partial_data_threshold": 0.5},
}

_TOP_LEVEL_KEYS = {"target_url", "allowed_hosts", "auth", *DEFAULTS}
_ZERO_ALLOWED = {"max_depth", "delay_ms", "max_response_body", "max_requests"}


def section(config, name):
    """Return one configuration section with defaults applied."""
    return {**DEFAULTS[name], **(config.get(name) or {})}


def _expected_type(default):
    if default is None:
        return (str, type(None))
    if isinstance(default, float):
        return (int, float)
    return type(default)


def _check_section(name, value):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object.")
    defaults = DEFAULTS[name]
    unknown = set(value) - set(defaults)
    if unknown:
        raise ValueError(f"Unknown {name} keys: {', '.join(sorted(unknown))}")
    for key, item in value.items():
        expected = _expected_type(defaults[key])
        if not isinstance(item, expected) or (isinstance(item, bool) and expected is not bool):
            raise ValueError(f"Invalid type for {name}.{key}.")
        if name in {"crawl", "execution"} and isinstance(item, int) and not isinstance(item, bool):
            if item < 0 or (item == 0 and key not in _ZERO_ALLOWED):
                raise ValueError(f"{name}.{key} must be a valid non-negative limit.")


def validate_config(data):
    """Check a configuration object and return a copy with defaults filled in."""
    if not isinstance(data, dict):
        raise ValueError("Configuration must be a JSON object.")
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        raise ValueError(f"Unknown configuration keys: {', '.join(sorted(unknown))}")
    if not isinstance(data.get("target_url"), str) or not data["target_url"].strip():
        raise ValueError("A non-empty target_url is required.")
    hosts = data.get("allowed_hosts")
    if (
        not isinstance(hosts, list)
        or not hosts
        or not all(isinstance(host, str) and host.strip() for host in hosts)
    ):
        raise ValueError("allowed_hosts must be a non-empty list of hostnames or host:port values.")

    config = copy.deepcopy(data)
    for name in DEFAULTS:
        _check_section(name, config.get(name, {}))
        config[name] = section(config, name)

    analysis = config["analysis"]
    if not 0 <= analysis["partial_data_threshold"] <= analysis["same_data_threshold"] <= 1:
        raise ValueError("Analysis thresholds must satisfy 0 <= partial <= same <= 1.")
    if not all(isinstance(m, str) and m.strip() for m in config["execution"]["allowed_methods"]):
        raise ValueError("execution.allowed_methods must contain non-empty strings.")
    patterns = config["crawl"]["exclude_patterns"]
    if not all(isinstance(pattern, str) for pattern in patterns):
        raise ValueError("crawl.exclude_patterns must contain regular-expression strings.")
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as error:
            raise ValueError(f"Invalid crawl exclusion pattern: {error}") from error
    if config["openapi"]["url"] and config["openapi"]["file"]:
        raise ValueError("Configure either openapi.url or openapi.file, not both.")

    auth = config.setdefault("auth", {})
    if not isinstance(auth, dict) or not isinstance(auth.get("accounts", {}), dict):
        raise ValueError("auth and auth.accounts must be JSON objects.")
    for name, account in auth.get("accounts", {}).items():
        if isinstance(account, dict) and "login" in account:
            validate_login_settings(name, account["login"])
    return config


def load_config(path):
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Configuration file not found: {source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON configuration: {error}") from error
    return validate_config(data)
