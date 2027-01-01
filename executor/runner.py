"""Execution of generated test cases and the control requests that make a verdict reliable."""

import asyncio
import hashlib
import json
import logging
import time
from urllib.parse import unquote

import httpx

from auth.auth_manager import build_headers, login_is_due, refresh_session
from core.config import SAFE_METHODS, section
from core.redaction import REDACTED, clean_headers, sanitize_response_body
from core.scope import Scope

logger = logging.getLogger(__name__)

ACCEPT = "application/json, */*"


def _method(test_case):
    request = test_case.get("request") or {}
    return str(request.get("method") or test_case.get("method") or "").upper()


def validate_test_case(test_case, config):
    """Return (allowed, reason). A test case runs only if it passes every safety rule."""
    execution = section(config, "execution")
    if not execution["enabled"]:
        return False, "Test case execution is disabled."

    request = test_case.get("request")
    if not isinstance(request, dict):
        return False, "Missing request object."
    method, url = _method(test_case), request.get("url")
    if not method or not isinstance(url, str):
        return False, "Invalid request method or URL."

    allowed, reason = Scope.from_config(config).validate_request(url)
    if not allowed:
        return False, reason
    if method not in {str(item).upper() for item in execution["allowed_methods"]}:
        return False, f"HTTP method {method} is not allowed."
    if method not in SAFE_METHODS and not execution["allow_mutation"]:
        return False, "Potentially modifying request blocked."
    if method in {"GET", "HEAD"} and request.get("body") is not None:
        return False, f"Request body is not allowed for {method}."
    # Secrets are removed when traffic is captured. Sending the placeholder instead of
    # the real value would be rejected by the server and look like an access refusal.
    if REDACTED in unquote(url) or REDACTED in json.dumps(request.get("body"), default=str):
        return False, "Request contains redacted values and cannot be replayed faithfully."
    return True, None


async def send_request(client, method, request, headers, timeout_s, max_body):
    """Send one request; return (response summary, elapsed milliseconds)."""
    started = time.perf_counter()
    try:
        async with client.stream(
            method,
            request["url"],
            json=request.get("body"),
            headers=headers,
            timeout=timeout_s,
            follow_redirects=False,
        ) as response:
            raw, truncated = bytearray(), False
            async for chunk in response.aiter_bytes():
                room = max_body - len(raw)
                if len(chunk) > room:
                    raw += chunk[:room]
                    truncated = True
                    break
                raw += chunk
            result = {
                "status": response.status_code,
                "final_url": str(response.url),
                "headers": clean_headers(dict(response.headers)),
                "body": None
                if truncated
                else sanitize_response_body(
                    raw.decode("utf-8", errors="replace"), response.headers.get("content-type", "")
                ),
                "body_truncated": truncated,
                "body_size": len(raw),
                "body_sha256": None if truncated else hashlib.sha256(raw).hexdigest(),
                "error": None,
            }
    except (httpx.HTTPError, ValueError) as error:
        result = {
            "status": None,
            "final_url": None,
            "headers": {},
            "body": None,
            "body_truncated": False,
            "body_size": 0,
            "body_sha256": None,
            "error": f"{type(error).__name__}: {error}",
        }
    return result, round((time.perf_counter() - started) * 1000, 2)


def _result_item(case, account, executed=False, status="skipped", reason=None):
    return {
        "test_case_id": case.get("id"),
        "source_account": account,
        "object_owner_account": case.get("object_owner_account"),
        "method": case.get("method"),
        "endpoint": case.get("endpoint"),
        "location": case.get("location"),
        "executed": executed,
        "status": status,
        "reason": reason,
        "execution_time": None,
        "response": None,
    }


async def execute_test_cases(test_cases, config, account_sessions=None):
    """Run test cases, plus owner and anonymous controls, within one request budget.

    Each safe test case costs 1 request, plus 1 anonymous control and 1 owner control when
    the owner's session is available. A case that does not fit in the remaining
    `max_requests` budget is skipped. Controls are never sent for methods that may modify data.
    """
    execution = section(config, "execution")
    if not isinstance(test_cases, list):
        raise ValueError("Test cases must be a list.")
    if not execution["enabled"]:
        return [
            _result_item(
                case, case.get("source_account"), reason="Test case execution is disabled."
            )
            for case in test_cases
        ]

    sessions = account_sessions or {}
    auth_config = config.get("auth") or {}
    timeout_s = max(1, execution["timeout_ms"]) / 1000
    max_body = max(0, execution["max_response_body"])
    delay_s = max(0, execution["delay_ms"]) / 1000
    controls_enabled = execution["controls"]
    max_requests = execution["max_requests"]
    control_cache = {}
    results, used = [], 0

    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False) as client:

        login_locks = {}

        async def send_once(case, account):
            """Send the case's request as `account` (None = without credentials)."""
            request = case["request"]
            headers = {"Accept": ACCEPT}
            if account is not None:
                session = sessions.get(account) or {}
                headers = build_headers(
                    auth_config,
                    account,
                    request["url"],
                    session.get("cookies", []),
                    session.get("captured_headers", {}),
                )
                headers.setdefault("Accept", ACCEPT)
            return await send_request(client, _method(case), request, headers, timeout_s, max_body)

        async def renew_token(account):
            """Log in again when the account defines a login request and none ran recently."""
            session = sessions.get(account)
            if session is None:
                return False
            async with login_locks.setdefault(account, asyncio.Lock()):
                if not login_is_due(auth_config, account, session):
                    return False
                return await refresh_session(client, config, account, session, timeout_s)

        async def send(case, account):
            """Like send_once, but retry once with a fresh token after a 401.

            Short-lived tokens (a few minutes) expire between the browser session and the
            execution; without this the owner or source control returns 401 and the case
            can only be reported as needs_review.
            """
            response, elapsed = await send_once(case, account)
            if account is not None and response["status"] == 401 and await renew_token(account):
                response, elapsed = await send_once(case, account)
            return response, elapsed

        async def control(key, case, account):
            if key not in control_cache:
                if delay_s:
                    await asyncio.sleep(delay_s)
                control_cache[key] = (await send(case, account))[0]
            return control_cache[key]

        for case in test_cases:
            account = case.get("source_account") or "anonymous"
            valid, reason = validate_test_case(case, config)
            if not valid:
                results.append(_result_item(case, account, reason=reason))
                continue

            owner = case.get("object_owner_account")
            owner_available = sessions.get(owner) is not None
            needs_controls = (
                controls_enabled
                and _method(case) in SAFE_METHODS
                and case["request"].get("body") is None
            )
            control_cost = 1 + int(owner_available) if needs_controls else 0
            if used + 1 + control_cost > max_requests:
                results.append(
                    _result_item(
                        case,
                        account,
                        reason=f"Not run: max_requests limit ({max_requests}) would be exceeded.",
                    )
                )
                continue

            response, elapsed = await send(case, account)
            item = _result_item(
                case,
                account,
                executed=True,
                status="completed" if response["error"] is None else "error",
            )
            item.update(execution_time=elapsed, response=response)
            used += 1

            if needs_controls and item["status"] == "completed":
                url = case["request"]["url"]
                item["owner_response"] = (
                    await control(("owner", owner, url), case, owner) if owner_available else None
                )
                item["anonymous_response"] = await control(("anonymous", url), case, None)
                item["controls_run"] = True
                used += control_cost

            logger.info(
                "%s %s %s -> %s",
                item["test_case_id"],
                item["method"],
                item["endpoint"],
                response["status"] or response["error"],
            )
            results.append(item)
            if delay_s and case is not test_cases[-1]:
                await asyncio.sleep(delay_s)
    return results
