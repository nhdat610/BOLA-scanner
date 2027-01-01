"""Compare cross-account responses with control responses and classify each test case."""

import json
from collections import Counter

from core.config import DEFAULTS
from core.redaction import REDACTED


# Only these statuses show that access was refused. Anything else that is not a
# success (rate limit, server error, redirect, bad request ...) proves nothing.
DENIED_STATUSES = frozenset({401, 403, 404, 410})

# Top-level fields that describe the response rather than an object.
_ENVELOPE_KEYS = frozenset(
    {
        "status", "message", "success", "ok", "code", "statuscode", "total", "count",
        "page", "pages", "limit", "offset", "perpage", "currentpage", "lastpage",
        "from", "to", "next", "previous", "nextoffset", "previousoffset",
    }
)
_PAGINATION_KEYS = frozenset({"meta", "pagination", "links"})


def is_success_status(status):
    """Check whether an HTTP status code indicates success."""
    return isinstance(status, int) and 200 <= status < 300


def flatten_json(data, current_path="$"):
    """
    Extract scalar values from a nested JSON object.
    """
    result = {}

    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{current_path}.{key}"

            result.update(flatten_json(value, path))

    elif isinstance(data, list):
        for index, value in enumerate(data):
            path = f"{current_path}[{index}]"

            result.update(flatten_json(value, path))

    else:
        result[current_path] = data

    return result


def get_json_structure(data, current_path="$"):
    """
    Extract JSON paths and their data types.
    """
    structure = {}

    if isinstance(data, dict):
        structure[current_path] = "object"

        for key, value in data.items():
            path = f"{current_path}.{key}"

            structure.update(get_json_structure(value, path))

    elif isinstance(data, list):
        structure[current_path] = "array"

        if data:
            structure.update(get_json_structure(data[0], f"{current_path}[]"))

    elif data is None:
        structure[current_path] = "null"

    elif isinstance(data, bool):
        structure[current_path] = "boolean"

    elif isinstance(data, (int, float)):
        structure[current_path] = "number"

    else:
        structure[current_path] = "string"

    return structure


def compare_structure(body_a, body_b):
    """
    Compare the structure of two JSON response bodies.
    """
    if body_a is None or body_b is None:
        return {"comparable": False, "same_structure": None, "different_paths": []}

    structure_a = get_json_structure(body_a)
    structure_b = get_json_structure(body_b)

    all_paths = set(structure_a) | set(structure_b)

    different_paths = []

    for path in sorted(all_paths):
        if structure_a.get(path) != structure_b.get(path):
            different_paths.append(path)

    return {
        "comparable": True,
        "same_structure": len(different_paths) == 0,
        "different_paths": different_paths,
    }


def find_identifier_in_response(body, expected_value):
    """
    Find the expected object identifier in a JSON response.
    """
    if body is None or expected_value is None:
        return []

    flattened = flatten_json(body)

    matches = []

    for path, value in flattened.items():
        if str(value) == str(expected_value):
            matches.append(path)

    return matches


_ERROR_STATUS_WORDS = {
    "error",
    "fail",
    "failed",
    "failure",
    "forbidden",
    "denied",
    "unauthorized",
    "unauthorised",
    "not_found",
    "notfound",
}


def looks_like_error_body(body):
    """Detect "soft denials": HTTP 200 whose JSON body reports an error."""
    if not isinstance(body, dict):
        return False

    for key in ("error", "errors"):
        if body.get(key):
            return True

    if body.get("success") is False or body.get("ok") is False:
        return True

    status = body.get("status")
    if isinstance(status, str) and status.lower() in _ERROR_STATUS_WORDS:
        return True

    code = body.get("code") or body.get("statusCode")
    return isinstance(code, int) and code in (401, 403, 404)


def has_object_data(response):
    """False when a response carries nothing that could belong to one object.

    Empty lists and objects, bare status messages and pagination counters look
    the same for every account, so matching them says nothing about ownership.
    """
    body = response.get("body")
    if body is None:
        # A file download (PDF, image ...) is not parsed; an unparsed JSON body is no evidence.
        content_type = str((response.get("headers") or {}).get("content-type", "")).lower()
        return "json" not in content_type and int(response.get("body_size") or 0) > 0

    if isinstance(body, dict):
        kept = {}
        for key, value in body.items():
            name = str(key).replace("_", "").lower()
            if name in _PAGINATION_KEYS:
                continue
            if name in _ENVELOPE_KEYS and not isinstance(value, (dict, list)):
                continue
            kept[key] = value
        body = kept

    return any(
        value is not None and value != "" and not isinstance(value, bool)
        for value in flatten_json(body).values()
    )


def body_similarity(body_a, body_b):
    """Share of identical (path, value) pairs between two JSON bodies.

    Redacted values carry no information (two different users both have a redacted
    e-mail), so they are left out of the comparison instead of counting as a match.
    """
    if not isinstance(body_a, (dict, list)) or not isinstance(body_b, (dict, list)):
        return None

    flat_a = flatten_json(body_a)
    flat_b = flatten_json(body_b)

    if not flat_a and not flat_b:
        return 1.0 if body_a == body_b else None
    if not flat_a or not flat_b:
        return 0.0

    flat_a = {path: value for path, value in flat_a.items() if value != REDACTED}
    flat_b = {path: value for path, value in flat_b.items() if value != REDACTED}
    if not flat_a or not flat_b:
        return None

    same = sum(1 for path, value in flat_a.items() if path in flat_b and flat_b[path] == value)
    return round(same / max(len(flat_a), len(flat_b)), 3)


def response_similarity(response_a, response_b):
    """Similarity of two responses: identical raw body, then JSON content, then body hash."""
    hash_a = response_a.get("body_sha256")
    hash_b = response_b.get("body_sha256")

    if hash_a and hash_a == hash_b:
        return 1.0

    similarity = body_similarity(response_a.get("body"), response_b.get("body"))
    if similarity is not None:
        return similarity

    if hash_a and hash_b:
        return 0.0
    return None


def is_real_success(response):
    return bool(
        response
        and is_success_status(response.get("status"))
        and not looks_like_error_body(response.get("body"))
    )


def _snippet(body, limit=300):
    if body is None:
        return None

    text = json.dumps(body, ensure_ascii=False, default=str)

    return text if len(text) <= limit else text[:limit] + "..."


def _classify(execution_result, test_case, identifier_found, same_threshold, partial_threshold):
    """Return (classification, confidence, reason, details)."""
    response = execution_result.get("response") or {}
    status = response.get("status")
    body = response.get("body")

    owner = execution_result.get("owner_response")
    anonymous = execution_result.get("anonymous_response")
    controls = bool(execution_result.get("controls_run"))

    details = {
        "owner_status": (owner or {}).get("status"),
        "owner_similarity": None,
        "anonymous_status": (anonymous or {}).get("status"),
        "anonymous_similarity": None,
    }

    if not execution_result.get("executed"):
        return (
            "not_tested",
            None,
            execution_result.get("reason") or "Test case was not executed.",
            details,
        )

    if execution_result.get("status") != "completed":
        return ("needs_review", None, "Test execution did not complete successfully.", details)

    source = test_case.get("source_account")
    owner_account = test_case.get("object_owner_account")

    if source is None or owner_account is None or source == owner_account:
        return (
            "not_indicated",
            None,
            "The test case does not represent cross-account access.",
            details,
        )

    if controls and status == 401 and (owner or {}).get("status") == 401:
        return (
            "needs_review",
            None,
            "Both accounts received 401: the captured session looks invalid.",
            details,
        )

    if status in DENIED_STATUSES:
        return (
            "not_indicated",
            None,
            f"Access was refused or the object was not found (HTTP {status}).",
            details,
        )

    if not is_success_status(status):
        return (
            "needs_review",
            None,
            f"Inconclusive response (HTTP {status}): neither data nor a clear refusal.",
            details,
        )

    if looks_like_error_body(body):
        return (
            "not_indicated",
            None,
            "HTTP success status, but the body reports an error (soft denial).",
            details,
        )

    if not controls:
        # No control data (for example unsafe method): weakest rule only.
        if identifier_found:
            return (
                "potential_bola",
                "low",
                "A successful cross-account request returned the requested "
                "identifier; no control requests were available to confirm.",
                details,
            )

        return (
            "needs_review",
            None,
            "The cross-account request succeeded, but the expected object "
            "identifier was not found in the response.",
            details,
        )

    # Control 1: public resource (readable without credentials).
    if is_real_success(anonymous):
        similarity = response_similarity(response, anonymous)
        details["anonymous_similarity"] = similarity

        if similarity is not None and similarity >= same_threshold:
            return (
                "not_indicated",
                None,
                "The same data is returned without authentication: the "
                "object is public, not protected.",
                details,
            )

    # Control 2: does the response contain the owner's data?
    if not is_real_success(owner):
        return (
            "needs_review",
            None,
            "The owner's own request did not succeed, so the response "
            "cannot be compared with the owner's data.",
            details,
        )

    similarity = response_similarity(response, owner)
    details["owner_similarity"] = similarity

    if not identifier_found and not has_object_data(response):
        return (
            "needs_review",
            None,
            "The response is empty or only reports a status, so it cannot show "
            "that another account's object was exposed.",
            details,
        )

    if similarity is not None and similarity >= same_threshold:
        return (
            "potential_bola",
            "high",
            "A cross-account request returned the same data as the "
            "owner's own request, and the object is not public.",
            details,
        )

    if identifier_found and similarity is not None and similarity >= partial_threshold:
        return (
            "potential_bola",
            "medium",
            "A cross-account request returned largely the owner's data "
            "including the requested identifier, and the object is not "
            "public.",
            details,
        )

    return (
        "needs_review",
        None,
        "The cross-account request succeeded but the response differs from "
        "the owner's data (possibly a filtered view); verify manually.",
        details,
    )


def analyze_execution_result(execution_result, test_case, thresholds=None):
    """
    Analyze one executed test case and its response.

    Classification:
      potential_bola - cross-account access returned the owner's non-public
                       data (confidence high/medium/low);
      needs_review   - inconclusive, a human should check;
      not_indicated  - tested, and no sign of BOLA;
      not_tested     - the test case was not run (never counted as safe).
    """
    response = execution_result.get("response") or {}

    status = response.get("status")
    body = response.get("body")

    source_account = test_case.get("source_account")
    owner_account = test_case.get("object_owner_account")
    expected_identifier = test_case.get("replacement_value")

    identifier_paths = find_identifier_in_response(body, expected_identifier)
    identifier_found = bool(identifier_paths)

    thresholds = {**DEFAULTS["analysis"], **(thresholds or {})}
    classification, confidence, reason, details = _classify(
        execution_result,
        test_case,
        identifier_found,
        float(thresholds["same_data_threshold"]),
        float(thresholds["partial_data_threshold"]),
    )

    if classification == "potential_bola" and test_case.get("shared_values_at_endpoint"):
        classification = "needs_review"
        confidence = None
        reason = (
            "Possible BOLA, but this endpoint also serves the same objects "
            "to several accounts (shared catalogue); verify the object's "
            "ownership manually. " + reason
        )

    owner_response = execution_result.get("owner_response") or {}

    structure = compare_structure(body, owner_response.get("body")) if owner_response else None

    evidence = {
        "cross_account_access": (
            source_account is not None
            and owner_account is not None
            and source_account != owner_account
        ),
        "http_status": status,
        "successful_response": is_success_status(status),
        "status_comparison": {
            "owner_status": details["owner_status"],
            "anonymous_status": details["anonymous_status"],
        },
        "owner_similarity": details["owner_similarity"],
        "anonymous_similarity": details["anonymous_similarity"],
        "expected_identifier": expected_identifier,
        "identifier_found": identifier_found,
        "identifier_paths": identifier_paths,
        "response_structure": structure,
        "response_size": response.get("body_size"),
        "response_sha256": response.get("body_sha256"),
        "response_snippet": _snippet(body),
    }

    return {
        "test_case_id": test_case.get("id"),
        "source_account": source_account,
        "object_owner_account": owner_account,
        "method": test_case.get("method"),
        "endpoint": test_case.get("endpoint"),
        "location": test_case.get("location"),
        "identifier_key": test_case.get("identifier_key"),
        "original_value": test_case.get("original_value"),
        "replacement_value": expected_identifier,
        "request_url": (test_case.get("request") or {}).get("url"),
        "response_status": status,
        "classification": classification,
        "confidence": confidence,
        "reason": reason,
        "evidence": evidence,
    }


def analyze_responses(test_cases, execution_results, thresholds=None):
    """
    Analyze all execution results and generate BOLA findings.
    """
    test_case_map = {case["id"]: case for case in test_cases}

    results = []

    for execution_result in execution_results:
        test_case = test_case_map.get(execution_result.get("test_case_id"))

        if test_case is None:
            continue

        results.append(analyze_execution_result(execution_result, test_case, thresholds))

    summary = Counter(item["classification"] for item in results)

    return {
        "total_test_cases": len(test_cases),
        "total_analyzed": len(results),
        "potential_bola": summary["potential_bola"],
        "needs_review": summary["needs_review"],
        "not_indicated": summary["not_indicated"],
        "not_tested": summary["not_tested"],
        "results": results,
    }
