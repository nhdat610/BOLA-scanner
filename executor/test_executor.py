import asyncio
import hashlib
import json
import time

from urllib.parse import urlsplit

import httpx

from auth.auth_manager import AuthenticationManager
from collector.redaction import is_sensitive_key


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "access_token",
    "refresh_token",
    "password",
    "secret",
    "api_key",
    "session",
    "email",
    "phone",
    "phonenumber",
    "fullname",
    "firstname",
    "lastname"
}


def get_allowed_hosts(config):
    hosts = config.get("allowed_hosts") or config.get(
        "scope", {}
    ).get("allowed_domains", [])

    return {str(host).lower() for host in hosts}


def _origin(url):
    parts = urlsplit(url)

    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None

    port = parts.port or (443 if parts.scheme == "https" else 80)

    return (
        parts.scheme.lower(),
        parts.hostname.lower(),
        port
    )


def is_url_in_scope(url, allowed_hosts):
    try:
        parts = urlsplit(url)

        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return False
        if parts.username is not None or parts.password is not None:
            return False
        entries = {str(host).lower() for host in allowed_hosts}
        hostname = parts.hostname.lower()
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return hostname in entries or f"{hostname}:{port}" in entries

    except ValueError:
        return False


def is_same_origin(url, target_url):
    return (
        _origin(url) is not None
        and _origin(url) == _origin(target_url)
    )


def validate_test_case(test_case, config):
    execution = config.get("execution", {})

    if not execution.get("enabled", True):
        return False, "Test case execution is disabled."

    request = test_case.get("request")

    if not isinstance(request, dict):
        return False, "Missing request object."

    method = str(
        request.get("method") or test_case.get("method") or ""
    ).upper()

    url = request.get("url")

    if not method or not isinstance(url, str):
        return False, "Invalid request method or URL."

    if not is_url_in_scope(url, get_allowed_hosts(config)):
        return False, "Request URL is outside the allowed scope."

    # Multiple explicitly allowed API hosts are supported. For the original
    # target host, retain its exact scheme/port. For additional hosts, allow
    # only their default HTTP(S) port unless host:port is explicitly listed.
    request_parts = urlsplit(url)
    target_parts = urlsplit(config.get("target_url", ""))
    request_port = request_parts.port or (443 if request_parts.scheme == "https" else 80)
    target_port = target_parts.port or (443 if target_parts.scheme == "https" else 80)
    if (request_parts.hostname or "").lower() == (target_parts.hostname or "").lower():
        if request_parts.scheme.lower() != target_parts.scheme.lower() or request_port != target_port:
            return False, "Request URL does not match the target origin's scheme and port."
    elif request_parts.port is not None and request_port != (443 if request_parts.scheme == "https" else 80):
        explicit_host_port = f"{request_parts.hostname.lower()}:{request_port}"
        if explicit_host_port not in get_allowed_hosts(config):
            return False, "Non-default port is not explicitly allowed for this API host."

    allowed_methods = {
        str(item).upper()
        for item in execution.get(
            "allowed_methods",
            list(SAFE_METHODS)
        )
    }

    if method not in allowed_methods:
        return False, f"HTTP method {method} is not allowed."

    if method not in SAFE_METHODS and not execution.get(
        "allow_mutation",
        False
    ):
        return False, "Potentially modifying request blocked."

    if method in {"GET", "HEAD"} and request.get("body") is not None:
        return False, f"Request body is not allowed for {method}."

    return True, None


def redact_data(data):
    if isinstance(data, dict):
        return {
            key: "[REDACTED]" if is_sensitive_key(key)
            else redact_data(value)
            for key, value in data.items()
        }

    if isinstance(data, list):
        return [
            redact_data(value)
            for value in data
        ]

    return data


def sanitize_response_body(raw, content_type):
    if not raw or "json" not in (content_type or "").lower():
        return None

    try:
        return redact_data(json.loads(raw))

    except (ValueError, TypeError):
        return None


def sanitize_headers(headers):
    return {
        key: "[REDACTED]" if key.lower() in SENSITIVE_KEYS else value
        for key, value in headers.items()
    }


async def _execute_one(client, test_case, timeout_ms, max_body, headers=None):
    request = test_case["request"]

    method = str(
        request.get("method") or test_case.get("method")
    ).upper()

    started = time.perf_counter()

    try:
        async with client.stream(
            method,
            request["url"],
            json=request.get("body") if request.get("body") is not None else None,
            headers=headers or {},
            timeout=timeout_ms / 1000,
            follow_redirects=False
        ) as response:

            chunks = []
            size = 0
            truncated = False

            async for chunk in response.aiter_bytes():
                remaining = max_body - size

                if remaining <= 0:
                    truncated = True
                    break

                chunks.append(chunk[:remaining])

                size += min(
                    len(chunk),
                    remaining
                )

                if len(chunk) > remaining:
                    truncated = True
                    break

            raw = b"".join(chunks)
            body_sha256 = (
                None if truncated else hashlib.sha256(raw).hexdigest()
            )

            content_type = response.headers.get(
                "content-type",
                ""
            )

            body = None if truncated else sanitize_response_body(
                raw.decode("utf-8", errors="replace"),
                content_type
            )

            result = {
                "status": response.status_code,
                "final_url": str(response.url),
                "headers": sanitize_headers(
                    dict(response.headers)
                ),
                "body": body,
                "body_truncated": truncated,
                "body_size": size,
                "body_sha256": body_sha256,
                "error": None
            }

    except (httpx.HTTPError, ValueError) as error:
        result = {
            "status": None,
            "final_url": None,
            "headers": {},
            "body": None,
            "body_truncated": False,
            "error": f"{type(error).__name__}: {error}"
        }

    return result, round(
        (time.perf_counter() - started) * 1000,
        2
    )


async def execute_account_test_cases(
    config,
    account_name,
    test_cases,
    session_data=None
):
    """
    Execute one account's test cases using the session captured during crawling.

    This function uses HTTPX only. It does not open a browser or ask the tester
    to log in again.
    """
    target_url = config["target_url"]

    execution = config.get("execution", {})

    timeout_ms = max(
        1,
        int(execution.get("timeout_ms", 10000))
    )

    delay_ms = max(
        0,
        int(execution.get("delay_ms", 500))
    )

    max_body = max(
        0,
        int(execution.get("max_response_body", 100000))
    )

    # Get the authentication data captured during crawling.
    session_data = session_data or {}

    cookies = session_data.get(
        "cookies",
        []
    )

    captured_headers = session_data.get(
        "captured_headers",
        {}
    )

    # Build authentication headers separately for each request URL. This is
    # important when the UI and API are on different allowed hosts: cookie
    # selection must use the API URL, not always the initial page URL.
    auth_manager = AuthenticationManager(config.get("auth", {}))
    results = []

    async with httpx.AsyncClient(
        timeout=timeout_ms / 1000,
        follow_redirects=False
    ) as client:

        for index, test_case in enumerate(test_cases):

            valid, reason = validate_test_case(
                test_case,
                config
            )

            item = {
                "test_case_id": test_case.get("id"),
                "source_account": account_name,
                "object_owner_account": test_case.get(
                    "object_owner_account"
                ),
                "method": test_case.get("method"),
                "endpoint": test_case.get("endpoint"),
                "location": test_case.get("location"),
                "executed": False,
                "status": "skipped",
                "reason": reason,
                "execution_time": None,
                "response": None
            }

            if valid:
                request_url = test_case["request"]["url"]
                request_headers = auth_manager.build_headers(
                    account_name,
                    request_url,
                    cookies,
                    captured_headers
                )
                request_headers.setdefault("Accept", "application/json, */*")

                response, elapsed = await _execute_one(
                    client,
                    test_case,
                    timeout_ms,
                    max_body,
                    request_headers
                )

                item["executed"] = True
                item["execution_time"] = elapsed
                item["response"] = response

                item["status"] = (
                    "completed"
                    if response["error"] is None
                    else "error"
                )

            results.append(item)

            if index < len(test_cases) - 1 and delay_ms:
                await asyncio.sleep(
                    delay_ms / 1000
                )

    return results


def _skipped_item(test_case, reason):
    return {
        "test_case_id": test_case.get("id"),
        "source_account": test_case.get("source_account"),
        "object_owner_account": test_case.get("object_owner_account"),
        "method": test_case.get("method"),
        "endpoint": test_case.get("endpoint"),
        "location": test_case.get("location"),
        "executed": False,
        "status": "skipped",
        "reason": reason,
        "execution_time": None,
        "response": None
    }


async def run_controls(config, results, test_cases, account_sessions):
    """Send the control requests that make a verdict reliable.

    For every executed (safe) test case:
      * owner baseline  - the same URL requested by the object's owner;
      * anonymous       - the same URL requested without any credentials.
    A cross-account success only means BOLA if it returns the owner's data
    and the object is not simply public.
    """
    execution = config.get("execution", {})

    if not execution.get("controls", True):
        return

    timeout_ms = max(1, int(execution.get("timeout_ms", 10000)))
    delay_ms = max(0, int(execution.get("delay_ms", 500)))
    max_body = max(0, int(execution.get("max_response_body", 100000)))

    case_map = {case["id"]: case for case in test_cases}
    auth_manager = AuthenticationManager(config.get("auth", {}))
    cache = {}

    async with httpx.AsyncClient(
        timeout=timeout_ms / 1000,
        follow_redirects=False
    ) as client:

        async def fetch(cache_key, case, headers):
            if cache_key not in cache:
                if delay_ms:
                    await asyncio.sleep(delay_ms / 1000)
                response, _ = await _execute_one(
                    client, case, timeout_ms, max_body, headers
                )
                cache[cache_key] = response
            return cache[cache_key]

        for item in results:
            if not item.get("executed") or item.get("status") != "completed":
                continue

            case = case_map.get(item["test_case_id"])
            request = (case or {}).get("request") or {}
            method = str(request.get("method") or "").upper()

            # Never repeat a request that might modify data.
            if method not in SAFE_METHODS or request.get("body") is not None:
                continue

            url = request["url"]
            owner = case.get("object_owner_account")
            session = (account_sessions or {}).get(owner)

            item["owner_response"] = None

            if session is not None:
                headers = auth_manager.build_headers(
                    owner,
                    url,
                    session.get("cookies", []),
                    session.get("captured_headers", {})
                )
                headers.setdefault("Accept", "application/json, */*")
                item["owner_response"] = await fetch(
                    ("owner", owner, url), case, headers
                )

            item["anonymous_response"] = await fetch(
                ("anonymous", url),
                case,
                {"Accept": "application/json, */*"}
            )

            item["controls_run"] = True


async def execute_test_cases(
    test_cases,
    config,
    account_sessions=None
):
    """
    Execute generated test cases using authentication captured by the crawler.

    Every generated test case gets exactly one result, in the same order, so
    coverage is always visible: cases that are not run are returned as
    "skipped" together with the reason (blocked method, out of scope,
    max_requests reached ...).
    """
    execution = config.get("execution", {})

    if not execution.get("enabled", True):
        print("Test case execution is disabled.")
        return []

    if not isinstance(test_cases, list):
        raise ValueError("Test cases must be a list.")

    max_requests = max(0, int(execution.get("max_requests", 50)))

    accounts = config.get("auth", {}).get("accounts", {})
    account_names = list(accounts) if accounts else ["anonymous"]
    account_sessions = account_sessions or {}

    results_by_id = {}
    executable = []

    for case in test_cases:
        valid, reason = validate_test_case(case, config)

        if valid:
            executable.append(case)
        else:
            results_by_id[case["id"]] = _skipped_item(case, reason)

    selected = executable[:max_requests]

    for case in executable[max_requests:]:
        results_by_id[case["id"]] = _skipped_item(
            case,
            f"Not run: max_requests limit ({max_requests}) reached."
        )

    for account_name in account_names:
        account_cases = [
            case for case in selected
            if case.get("source_account") == account_name
        ]

        if not account_cases:
            continue

        print(f"Starting HTTPX execution: {account_name}")

        session_data = account_sessions.get(account_name)

        if session_data is None:
            print(
                f"No browser session was captured for '{account_name}'. "
                "Configured authentication headers, if any, will still be used."
            )

        for item in await execute_account_test_cases(
            config, account_name, account_cases, session_data
        ):
            results_by_id[item["test_case_id"]] = item

    ordered = [
        results_by_id[case["id"]]
        for case in test_cases
        if case["id"] in results_by_id
    ]

    print("Sending control requests (owner baseline, anonymous)...")
    await run_controls(config, ordered, test_cases, account_sessions)

    return ordered
