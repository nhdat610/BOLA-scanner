import json
from collections import Counter


SUCCESS_STATUS_CODES = set(range(200, 300))


def is_success_status(status):
    """
    Check whether an HTTP status code indicates success.
    """
    return status in SUCCESS_STATUS_CODES


def flatten_json(data, current_path="$"):
    """
    Extract scalar values from a nested JSON object.
    """
    result = {}

    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{current_path}.{key}"

            result.update(
                flatten_json(value, path)
            )

    elif isinstance(data, list):
        for index, value in enumerate(data):
            path = f"{current_path}[{index}]"

            result.update(
                flatten_json(value, path)
            )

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

            structure.update(
                get_json_structure(value, path)
            )

    elif isinstance(data, list):
        structure[current_path] = "array"

        if data:
            structure.update(
                get_json_structure(data[0], f"{current_path}[]")
            )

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
        return {
            "comparable": False,
            "same_structure": None,
            "different_paths": []
        }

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
        "different_paths": different_paths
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


def find_counterpart(test_case, execution_results, test_cases):
    """
    Find the reciprocal cross-account test case.

    Example:
    A accesses B's object.
    B accesses A's object.
    """
    for other_result in execution_results:

        if other_result.get("test_case_id") == test_case.get("id"):
            continue

        other_case = test_cases.get(
            other_result.get("test_case_id")
        )

        if other_case is None:
            continue

        if (
            other_case.get("endpoint") == test_case.get("endpoint")
            and other_case.get("method") == test_case.get("method")
            and other_case.get("source_account")
                == test_case.get("object_owner_account")
            and other_case.get("object_owner_account")
                == test_case.get("source_account")
            and other_case.get("location") == test_case.get("location")
            and other_case.get("identifier_key") == test_case.get("identifier_key")
            and other_case.get("field_path") == test_case.get("field_path")
        ):
            return other_case, other_result

    return None, None


SAME_DATA_THRESHOLD = 0.8
PARTIAL_DATA_THRESHOLD = 0.5

_ERROR_STATUS_WORDS = {
    "error", "fail", "failed", "failure", "forbidden", "denied",
    "unauthorized", "unauthorised", "not_found", "notfound",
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


def body_similarity(body_a, body_b):
    """Share of identical (path, value) pairs between two JSON bodies."""
    if not isinstance(body_a, (dict, list)) or not isinstance(body_b, (dict, list)):
        return None

    flat_a = flatten_json(body_a)
    flat_b = flatten_json(body_b)

    if not flat_a and not flat_b:
        return 1.0 if body_a == body_b else None

    if not flat_a or not flat_b:
        return 0.0

    same = sum(
        1 for path, value in flat_a.items()
        if path in flat_b and flat_b[path] == value
    )

    return round(same / max(len(flat_a), len(flat_b)), 3)


def response_similarity(response_a, response_b):
    """Similarity of two responses: JSON content first, body hash otherwise."""
    similarity = body_similarity(
        response_a.get("body"), response_b.get("body")
    )

    if similarity is not None:
        return similarity

    hash_a = response_a.get("body_sha256")
    hash_b = response_b.get("body_sha256")

    if hash_a and hash_b:
        return 1.0 if hash_a == hash_b else 0.0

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


def _classify(execution_result, test_case, identifier_found):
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
            "not_tested", None,
            execution_result.get("reason") or "Test case was not executed.",
            details
        )

    if execution_result.get("status") != "completed":
        return (
            "needs_review", None,
            "Test execution did not complete successfully.",
            details
        )

    source = test_case.get("source_account")
    owner_account = test_case.get("object_owner_account")

    if source is None or owner_account is None or source == owner_account:
        return (
            "not_indicated", None,
            "The test case does not represent cross-account access.",
            details
        )

    if controls and status == 401 and (owner or {}).get("status") == 401:
        return (
            "needs_review", None,
            "Both accounts received 401: the captured session looks invalid.",
            details
        )

    if not is_success_status(status):
        return (
            "not_indicated", None,
            f"Access was refused or the object was not found (HTTP {status}).",
            details
        )

    if looks_like_error_body(body):
        return (
            "not_indicated", None,
            "HTTP success status, but the body reports an error "
            "(soft denial).",
            details
        )

    if not controls:
        # No control data (for example unsafe method): weakest rule only.
        if identifier_found:
            return (
                "potential_bola", "low",
                "A successful cross-account request returned the requested "
                "identifier; no control requests were available to confirm.",
                details
            )

        return (
            "needs_review", None,
            "The cross-account request succeeded, but the expected object "
            "identifier was not found in the response.",
            details
        )

    # Control 1: public resource (readable without credentials).
    if is_real_success(anonymous):
        similarity = response_similarity(response, anonymous)
        details["anonymous_similarity"] = similarity

        if similarity is not None and similarity >= SAME_DATA_THRESHOLD:
            return (
                "not_indicated", None,
                "The same data is returned without authentication: the "
                "object is public, not protected.",
                details
            )

    # Control 2: does the response contain the owner's data?
    if not is_real_success(owner):
        return (
            "needs_review", None,
            "The owner's own request did not succeed, so the response "
            "cannot be compared with the owner's data.",
            details
        )

    similarity = response_similarity(response, owner)
    details["owner_similarity"] = similarity

    if similarity is not None and similarity >= SAME_DATA_THRESHOLD:
        return (
            "potential_bola", "high",
            "A cross-account request returned the same data as the "
            "owner's own request, and the object is not public.",
            details
        )

    if (
        identifier_found
        and similarity is not None
        and similarity >= PARTIAL_DATA_THRESHOLD
    ):
        return (
            "potential_bola", "medium",
            "A cross-account request returned largely the owner's data "
            "including the requested identifier, and the object is not "
            "public.",
            details
        )

    return (
        "needs_review", None,
        "The cross-account request succeeded but the response differs from "
        "the owner's data (possibly a filtered view); verify manually.",
        details
    )


def analyze_execution_result(
    execution_result,
    test_case,
    counterpart_result=None
):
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

    classification, confidence, reason, details = _classify(
        execution_result, test_case, identifier_found
    )

    if classification == "potential_bola" and test_case.get(
        "shared_values_at_endpoint"
    ):
        classification = "needs_review"
        confidence = None
        reason = (
            "Possible BOLA, but this endpoint also serves the same objects "
            "to several accounts (shared catalogue); verify the object's "
            "ownership manually. " + reason
        )

    owner_response = (
        execution_result.get("owner_response")
        or (counterpart_result or {}).get("response")
        or {}
    )

    structure = (
        compare_structure(body, owner_response.get("body"))
        if owner_response else None
    )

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
        "evidence": evidence
    }


def analyze_responses(test_cases, execution_results):
    """
    Analyze all execution results and generate BOLA findings.
    """
    test_case_map = {case["id"]: case for case in test_cases}

    results = []

    for execution_result in execution_results:
        test_case = test_case_map.get(execution_result.get("test_case_id"))

        if test_case is None:
            continue

        results.append(
            analyze_execution_result(execution_result, test_case)
        )

    summary = Counter(item["classification"] for item in results)

    return {
        "total_test_cases": len(test_cases),
        "total_analyzed": len(results),
        "potential_bola": summary["potential_bola"],
        "needs_review": summary["needs_review"],
        "not_indicated": summary["not_indicated"],
        "not_tested": summary["not_tested"],
        "results": results
    }
