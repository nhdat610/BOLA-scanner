"""Generate cross-account identifier substitution test cases."""

import re
from copy import deepcopy
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from analyzer.identifier_analyzer import analyze_request, collect_response_values, normalize_key
from core.config import SAFE_METHODS

REQUEST_IDENTIFIER_LOCATIONS = {"path", "query", "body"}

# Words that name a credential in a request body. A state-changing request that
# submits one (login, registration, password change ...) is not an object
# access test. This is a property of the request itself, not of any website.
_CREDENTIAL_WORDS = {"password", "passwd", "pwd", "passcode", "otp", "secret"}

# Response fields that hand out a credential. Used only to rank a request
# lower; it never removes a test case.
_CREDENTIAL_RESPONSE_KEYS = {
    "token",
    "accesstoken",
    "refreshtoken",
    "idtoken",
    "jwt",
    "sessionid",
}

# Ranking adjustments (see _priority).
_SAFE_METHOD_BONUS = 1
_AUTH_LIKE_PENALTY = 3


def replace_path_identifier(url, index, new_value):
    parts = urlsplit(url)
    segments = parts.path.split("/")
    if index < 0 or index >= len(segments):
        return None
    segments[index] = str(new_value)
    return urlunsplit((parts.scheme, parts.netloc, "/".join(segments), parts.query, ""))


def replace_query_identifier(url, key, new_value):
    parts = urlsplit(url)
    parameters = parse_qsl(parts.query, keep_blank_values=True)
    replaced = False
    result = []
    for name, value in parameters:
        if name == key and not replaced:
            result.append((name, str(new_value)))
            replaced = True
        else:
            result.append((name, value))
    if not replaced:
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(result), ""))


def replace_body_identifier(body, field_path, new_value):
    result = deepcopy(body)
    if not isinstance(result, (dict, list)) or not isinstance(field_path, str):
        return None
    tokens = re.findall(r"[^.\[\]]+|\[\d+\]", field_path[2:])
    if not tokens:
        return None
    current = result
    for token in tokens[:-1]:
        if token.startswith("["):
            index = int(token[1:-1])
            if not isinstance(current, list) or index >= len(current):
                return None
            current = current[index]
        else:
            if not isinstance(current, dict) or token not in current:
                return None
            current = current[token]
    final = tokens[-1]
    if final.startswith("["):
        index = int(final[1:-1])
        if not isinstance(current, list) or index >= len(current):
            return None
        current[index] = new_value
    else:
        if not isinstance(current, dict) or final not in current:
            return None
        current[final] = new_value
    return result


def replace_identifier(record, identifier, new_value):
    request = {
        "method": str(record.get("method", "GET")).upper(),
        "url": record.get("url"),
        "body": deepcopy(record.get("request_body")),
    }
    location = identifier.get("location")
    if location == "path":
        request["url"] = replace_path_identifier(
            request["url"], identifier.get("segment_index", -1), new_value
        )
    elif location == "query":
        request["url"] = replace_query_identifier(request["url"], identifier.get("key"), new_value)
    elif location == "body":
        request["body"] = replace_body_identifier(
            request["body"], identifier.get("field_path"), new_value
        )
    else:
        return None
    if request["url"] is None:
        return None
    if location == "body" and request["body"] is None:
        return None
    return request


def _iter_keys(data):
    """Yield every key (normalised) of a nested JSON structure."""
    stack = [data]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                yield normalize_key(key)
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            stack.extend(item for item in current if isinstance(item, (dict, list)))


def _has_credential_field(body):
    for key in _iter_keys(body):
        if key.replace("_", "") in _CREDENTIAL_WORDS:
            return True
        if any(part in _CREDENTIAL_WORDS for part in key.split("_")):
            return True
    return False


def _is_credential_request(record):
    """A state-changing request that submits a credential (login, signup,
    password change). It is excluded from object-level tests.

    The decision depends only on the request itself (method and body), never
    on the name of a path or a service. Safe methods are never excluded here:
    they cannot create a session or change an account.
    """
    method = str(record.get("method", "GET")).upper()
    if method in SAFE_METHODS:
        return False
    return _has_credential_field(record.get("request_body"))


def _is_auth_like(record):
    """Looks like an authentication exchange; used only to rank it lower."""
    if _has_credential_field(record.get("request_body")):
        return True
    response = record.get("response")
    body = response.get("body") if isinstance(response, dict) else None
    if isinstance(body, dict):
        for key in body:
            if normalize_key(key).replace("_", "") in _CREDENTIAL_RESPONSE_KEYS:
                return True
    return False


def _priority(base, method, auth_like):
    """Execution order hint: stronger identifier evidence first.

    Ordering matters only when max_requests is smaller than the number of
    generated test cases; nothing is dropped because of it.
    """
    score = int(base.get("score") or 0)
    if method in SAFE_METHODS:
        score += _SAFE_METHOD_BONUS
    if auth_like:
        score -= _AUTH_LIKE_PENALTY
    return score


def _identifier_signature(item):
    # Path identifiers also keep their position, so that /a/{id}/b/{id} never
    # mixes the first identifier with the second one.
    return (
        item.get("location"),
        item.get("key"),
        item.get("field_path"),
        item.get("segment_index"),
    )


def _is_usable_record(record):
    """A record can seed or receive a test only if its object really exists.

    Records without a "response" key (imported traffic) are accepted. Records
    with a failed/missing response, a non-2xx status, or a non-JSON response
    (HTML pages, SPA routes, static files) are not API objects.
    """
    if "response" not in record:
        return True
    response = record.get("response")
    if not isinstance(response, dict):
        return False
    status = response.get("status")
    if status is not None and not 200 <= int(status) < 300:
        return False
    if response.get("body") is not None:
        return True
    content_type = str((response.get("headers") or {}).get("content-type", "")).lower()
    if "json" in content_type:
        return True

    # A bounded OpenAPI GET probe may return a binary representation (PDF, image,
    # etc.). Its identifier provenance comes from the account's collection
    # response; the response hash can still be compared with owner/anonymous
    # controls, even though there is no JSON body to parse.
    return bool(
        record.get("resource_type") == "openapi_probe"
        and response.get("body_sha256")
        and int(response.get("body_size") or 0) > 0
    )


is_usable_record = _is_usable_record


def _interleave(groups):
    """Round-robin over groups so a request cap never starves one endpoint
    or one account."""
    ordered = []
    queues = [list(items) for items in groups.values()]
    while any(queues):
        for queue in queues:
            if queue:
                ordered.append(queue.pop(0))
    return ordered


def generate_test_cases(account_records, max_per_group=6):
    """Generate cross-account identifier substitution tests.

    A test "account A requests an object identifier taken from account B" is
    generated only when it is meaningful:

    * the identifier was seen for exactly ONE account at the same endpoint
      and position (values seen by several accounts are shared/public);
    * the owner's own request for it succeeded with a JSON response;
    * the source account has not already requested that URL itself;
    * the request is unique per (source, owner, endpoint, position, value),
      and at most `max_per_group` values are tested per group.

    Test cases are ordered by evidence strength (identifier score), with a
    round-robin over groups so that no endpoint or account is starved.
    """
    identifiers = {}
    total_request_identifiers = 0
    total_response_identifiers = 0

    # Values the application returned to each account (provenance signal).
    known_values = {
        account: collect_response_values(records) for account, records in account_records.items()
    }

    for account, records in account_records.items():
        identifiers[account] = []
        for record in records:
            for item in analyze_request(record, account, known_values[account]):
                item["record"] = record
                identifiers[account].append(item)
                if item["location"] == "response":
                    total_response_identifiers += 1
                else:
                    total_request_identifiers += 1

    # (method, endpoint, signature) -> value -> set of accounts that used it.
    holders = {}
    for account, items in identifiers.items():
        for item in items:
            if item.get("location") not in REQUEST_IDENTIFIER_LOCATIONS:
                continue
            record = item["record"]
            if _is_credential_request(record):
                continue
            if not _is_usable_record(record):
                continue
            key = (item["method"], item["endpoint"], _identifier_signature(item))
            entry = holders.setdefault(key, {}).setdefault(
                str(item["value"]), {"accounts": set(), "raw": item["value"]}
            )
            entry["accounts"].add(account)

    # Values used by several accounts at the same endpoint reveal a shared
    # catalogue (articles, products, public profiles ...). Such values are
    # never tested, and the endpoint's other tests are flagged so that the
    # comparator will not report them as BOLA with full confidence.
    shared_per_endpoint = {
        key: sum(1 for entry in values.values() if len(entry["accounts"]) > 1)
        for key, values in holders.items()
    }

    own_urls = {
        account: {record.get("url") for record in records}
        for account, records in account_records.items()
    }

    stats = {
        "excluded_shared_or_public": sum(shared_per_endpoint.values()),
        "excluded_duplicate": 0,
        "excluded_capped": 0,
        "excluded_already_requested": 0,
        "excluded_not_replaceable": 0,
        "excluded_credential_request": 0,
    }
    groups = {}
    seen = set()

    for account, items in identifiers.items():
        for base in items:
            if base.get("location") not in REQUEST_IDENTIFIER_LOCATIONS:
                continue
            record = base["record"]
            if _is_credential_request(record):
                stats["excluded_credential_request"] += 1
                continue
            if not _is_usable_record(record):
                continue

            method = base["method"]
            endpoint = base["endpoint"]
            signature = _identifier_signature(base)
            key = (method, endpoint, signature)
            priority = _priority(base, method, _is_auth_like(record))

            for value, entry in holders.get(key, {}).items():
                accounts = entry["accounts"]
                if account in accounts:
                    continue  # the source account already uses this value
                if len(accounts) != 1:
                    continue
                owner = next(iter(accounts))
                if str(base.get("value")) == value:
                    continue

                group = (account, owner, method, endpoint, signature)
                unique_key = group + (value,)
                if unique_key in seen:
                    stats["excluded_duplicate"] += 1
                    continue
                seen.add(unique_key)

                modified = replace_identifier(record, base, value)
                if modified is None:
                    stats["excluded_not_replaceable"] += 1
                    continue
                if modified["url"] in own_urls.get(account, set()):
                    stats["excluded_already_requested"] += 1
                    continue

                groups.setdefault(group, []).append(
                    {
                        "source_account": account,
                        "object_owner_account": owner,
                        "method": method,
                        "endpoint": endpoint,
                        "location": base["location"],
                        "identifier_key": base["key"],
                        "field_path": base.get("field_path"),
                        "original_value": base["value"],
                        "replacement_value": entry["raw"],
                        "request": modified,
                        "shared_values_at_endpoint": shared_per_endpoint.get(key, 0),
                        "identifier_signals": base.get("signals", []),
                        "priority": priority,
                        "safe_method": method in SAFE_METHODS,
                        "status": "generated",
                        "executed": False,
                    }
                )

    # Cap per group AFTER ranking, so the strongest candidates are kept.
    for bucket in groups.values():
        bucket.sort(key=lambda case: -case["priority"])  # stable sort
        if max_per_group and len(bucket) > max_per_group:
            stats["excluded_capped"] += len(bucket) - max_per_group
            del bucket[max_per_group:]

    ranked_groups = dict(
        sorted(
            groups.items(),
            key=lambda item: -max(case["priority"] for case in item[1]),
        )
    )

    test_cases = [
        {"id": f"TC{number:03d}", **case}
        for number, case in enumerate(_interleave(ranked_groups), start=1)
    ]

    public_identifiers = {
        account: [{key: value for key, value in item.items() if key != "record"} for item in items]
        for account, items in identifiers.items()
    }

    return {
        "total_identifiers": total_request_identifiers + total_response_identifiers,
        "total_request_identifiers": total_request_identifiers,
        "total_response_identifiers": total_response_identifiers,
        "total_test_cases": len(test_cases),
        "stats": stats,
        "identifiers": public_identifiers,
        "test_cases": test_cases,
    }
