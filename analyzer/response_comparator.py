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


def analyze_execution_result(
    execution_result,
    test_case,
    counterpart_result=None
):
    """
    Analyze one executed test case and its response.
    """
    response = execution_result.get("response") or {}

    status = response.get("status")
    body = response.get("body")

    source_account = test_case.get("source_account")
    owner_account = test_case.get("object_owner_account")

    expected_identifier = test_case.get(
        "replacement_value"
    )

    # 1. Compare HTTP status.
    successful = is_success_status(status)

    # Compare status codes between reciprocal test cases.
    counterpart_status = None

    if counterpart_result is not None:
        other_response = (
            counterpart_result.get("response") or {}
        )

        counterpart_status = other_response.get("status")

    status_comparison = {
        "counterpart_status": counterpart_status,
        "same_status": (
            status == counterpart_status
            if counterpart_status is not None
            else None
        )
    }

    # 2. Analyze JSON response structure.
    structure = None

    if counterpart_result is not None:
        other_response = (
            counterpart_result.get("response") or {}
        )

        structure = compare_structure(
            body,
            other_response.get("body")
        )

    # 3. Find the requested object identifier.
    identifier_paths = find_identifier_in_response(
        body,
        expected_identifier
    )

    identifier_found = bool(identifier_paths)

    # 4. Check cross-account access.
    cross_account = (
        source_account is not None
        and owner_account is not None
        and source_account != owner_account
    )

    # 5. Generate evidence.
    evidence = {
        "cross_account_access": cross_account,
        "http_status": status,
        "successful_response": successful,
        "status_comparison": status_comparison,
        "expected_identifier": expected_identifier,
        "identifier_found": identifier_found,
        "identifier_paths": identifier_paths,
        "response_structure": structure
    }

    # 6. Classify the result.
    if not execution_result.get("executed"):
        classification = "not_indicated"
        reason = "Test case was not executed."

    elif execution_result.get("status") != "completed":
        classification = "needs_review"
        reason = "Test execution did not complete successfully."

    elif not cross_account:
        classification = "not_indicated"
        reason = "The test case does not represent cross-account access."

    elif not successful:
        classification = "not_indicated"
        reason = "The server did not return a successful response."

    elif identifier_found:
        classification = "potential_bola"
        reason = (
            "A successful cross-account request returned "
            "the requested identifier of another account's object."
        )

    else:
        classification = "needs_review"
        reason = (
            "The cross-account request succeeded, "
            "but the expected object identifier was not found "
            "in the response."
        )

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
        "response_status": status,
        "classification": classification,
        "reason": reason,
        "evidence": evidence
    }


def analyze_responses(test_cases, execution_results):
    """
    Analyze all execution results and generate BOLA findings.
    """
    test_case_map = {
        case["id"]: case
        for case in test_cases
    }

    results = []

    for execution_result in execution_results:

        test_case = test_case_map.get(
            execution_result.get("test_case_id")
        )

        if test_case is None:
            continue

        # Find the reciprocal test case.
        _, counterpart_result = find_counterpart(
            test_case,
            execution_results,
            test_case_map
        )

        result = analyze_execution_result(
            execution_result,
            test_case,
            counterpart_result
        )

        results.append(result)

    summary = Counter(
        item["classification"]
        for item in results
    )

    return {
        "total_test_cases": len(test_cases),
        "total_analyzed": len(results),
        "potential_bola": summary["potential_bola"],
        "needs_review": summary["needs_review"],
        "not_indicated": summary["not_indicated"],
        "results": results
    }