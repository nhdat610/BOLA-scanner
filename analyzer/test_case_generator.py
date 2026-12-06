import re
from copy import deepcopy
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from analyzer.identifier_analyzer import analyze_request


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
REQUEST_IDENTIFIER_LOCATIONS = {"path", "query", "body"}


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
        request["url"] = replace_query_identifier(
            request["url"], identifier.get("key"), new_value
        )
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


def _is_auth_or_registration_request(record):
    """Avoid treating login/registration identifiers as object access tests."""
    from urllib.parse import urlsplit

    parts = urlsplit(record.get("url", ""))
    segments = {segment.lower() for segment in parts.path.split("/") if segment}
    auth_segments = {"auth", "identity", "login", "logout", "register", "signup", "signin", "session", "token", "refresh"}
    if segments & auth_segments:
        return True

    method = str(record.get("method", "GET")).upper()
    body = record.get("request_body")
    if method == "POST" and isinstance(body, dict):
        # Common account-creation payloads are not object-level access tests.
        flattened_keys = set()
        stack = [body]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                flattened_keys.update(str(key).lower() for key in current)
                stack.extend(value for value in current.values() if isinstance(value, (dict, list)))
            elif isinstance(current, list):
                stack.extend(current)
        if {"email", "password"}.issubset(flattened_keys) and segments & {"user", "users", "account", "accounts"}:
            return True
    return False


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
    content_type = str(
        (response.get("headers") or {}).get("content-type", "")
    ).lower()
    return "json" in content_type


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
    """
    identifiers = {}
    total_request_identifiers = 0
    total_response_identifiers = 0

    for account, records in account_records.items():
        identifiers[account] = []
        for record in records:
            for item in analyze_request(record, account):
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
            if _is_auth_or_registration_request(record):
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
    }
    groups = {}
    seen = set()

    for account, items in identifiers.items():
        for base in items:
            if base.get("location") not in REQUEST_IDENTIFIER_LOCATIONS:
                continue
            record = base["record"]
            if _is_auth_or_registration_request(record):
                continue
            if not _is_usable_record(record):
                continue

            method = base["method"]
            endpoint = base["endpoint"]
            signature = _identifier_signature(base)
            key = (method, endpoint, signature)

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

                bucket = groups.setdefault(group, [])
                if max_per_group and len(bucket) >= max_per_group:
                    stats["excluded_capped"] += 1
                    continue
                bucket.append({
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
                    "safe_method": method in SAFE_METHODS,
                    "status": "generated",
                    "executed": False,
                })

    test_cases = _interleave(groups)
    for number, case in enumerate(test_cases, start=1):
        case["id"] = f"TC{number:03d}"
        # keep "id" first in the JSON output
        test_cases[number - 1] = {"id": case.pop("id"), **case}

    public_identifiers = {
        account: [
            {key: value for key, value in item.items() if key != "record"}
            for item in items
        ]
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
